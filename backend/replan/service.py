"""
replan(): rebuild a store's day so no bay or technician sits idle while a part is on its way.

It loads today's open repair orders, works out what each one needs (skills, labour time,
the earliest it can start), runs the CP-SAT scheduler, saves the result as the store's live
plan, and describes what changed in plain words.
"""
import json
import logging
import math
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

import clock
from config import settings
import re

from models import AppState, Bay, JobPart, Message, Part, Plan, RepairOrder, Schedule, Stall, Technician, Vehicle
from replan.scheduler import Job, Tech, solve
from replan.validate import check_result
from spot.parts_map import parts_for_job

OPEN_RO = ("scheduled", "in_progress", "stalled")

log = logging.getLogger(__name__)


def _now() -> datetime:
    """The current local time (tests pin it)."""
    return clock.now()


def fmt(dt: Optional[datetime]) -> str:
    return dt.strftime("%I:%M %p").lstrip("0") if dt else ""


def possessive(customer: str, start: bool = False) -> str:
    """"Sarah's", or "the walk-in Camry's" for a walk-in labelled "Walk-in · Camry"."""
    if customer.startswith("Walk-in · "):
        text = f"the walk-in {customer.split(' · ', 1)[1]}'s"
        return text[0].upper() + text[1:] if start else text
    return f"{customer}'s"


def fmt_range(a: datetime, b: datetime) -> str:
    """'10:30–11:30 AM' (one AM/PM when both share it), else '11:30 AM–1:00 PM'."""
    if a.strftime("%p") == b.strftime("%p"):
        return f"{a.strftime('%I:%M').lstrip('0')}–{fmt(b)}"
    return f"{fmt(a)}–{fmt(b)}"


def _slot() -> int:
    return settings.SLOT_MINUTES


def floor_slot(dt: datetime) -> datetime:
    return dt.replace(minute=dt.minute - dt.minute % _slot(), second=0, microsecond=0)


def ceil_slot(dt: datetime) -> datetime:
    f = floor_slot(dt)
    return f if f == dt else f + timedelta(minutes=_slot())


def _hhmm(value: str) -> Tuple[int, int]:
    h, m = value.split(":")
    return int(h), int(m)


def shift_window(tech: Technician, now: datetime) -> Tuple[datetime, datetime]:
    """A technician's shift as datetimes around `now` (handles shifts that cross midnight)."""
    day = now.date()
    s = datetime.combine(day, datetime.min.time()).replace(hour=_hhmm(tech.shift_start)[0], minute=_hhmm(tech.shift_start)[1])
    e = datetime.combine(day, datetime.min.time()).replace(hour=_hhmm(tech.shift_end)[0], minute=_hhmm(tech.shift_end)[1])
    if e <= s:
        if now < e:
            s -= timedelta(days=1)
        else:
            e += timedelta(days=1)
    return s, e


def _vehicle_label(db: Session, vin: str) -> str:
    v = db.query(Vehicle).filter(Vehicle.vin == vin).first()
    return f"{v.year} {v.make} {v.model}" if v else vin


def _job_type_for(category: str, db: Session) -> Optional[str]:
    row = db.query(JobPart).filter(JobPart.part_category == category).order_by(JobPart.id).first()
    return row.job_type if row else None


def _arrival(ro: RepairOrder, db: Session) -> Tuple[Optional[datetime], Optional[Plan]]:
    """When the approved part(s) for this job arrive; None if any delivery time is unconfirmed."""
    plan = (
        db.query(Plan)
        .filter(Plan.ro_id == ro.id, Plan.status == "approved")
        .order_by(Plan.id.desc())
        .first()
    )
    if not plan:
        return None, None
    chosen = (plan.chosen_option or {}).get("options", [])
    times = [c.get("arrives_at") for c in chosen]
    if not chosen or any(t is None for t in times):
        return None, plan
    return max(datetime.fromisoformat(t) for t in times), plan


def _label(ro: RepairOrder, extra: List[str]) -> str:
    base = ro.job_type.capitalize()
    return f"{base} + {' + '.join(extra)}" if extra else base


def job_name(label: str, idx: int) -> str:
    """'brake job' for the booked job, 'water pump job' for a repair found during it."""
    return label.lower() if idx == 0 else f"{label.lower()} job"


# --- The manager's choice for a car that doesn't fit today (overtime, or book tomorrow) ---

def _decision_key(ro_id: int) -> str:
    return f"ro_decision:{ro_id}"


def get_decision(ro_id: int, db: Session) -> Optional[Dict[str, Any]]:
    row = db.query(AppState).filter(AppState.key == _decision_key(ro_id)).first()
    return json.loads(row.value) if row else None


def set_decision(ro_id: int, value: Dict[str, Any], db: Session) -> None:
    row = db.query(AppState).filter(AppState.key == _decision_key(ro_id)).first()
    if row:
        row.value = json.dumps(value)
    else:
        db.add(AppState(key=_decision_key(ro_id), value=json.dumps(value)))
    db.flush()


TOLD_RE = re.compile(r"ready (tomorrow )?at (\d{1,2}:\d{2} [AP]M)|won't be ready today", re.IGNORECASE)


ANY_TIME_RE = re.compile(r"(\d{1,2}:\d{2}\s?[AaPp]\.?[Mm]\.?)")
NEWS_BY_WORDS = ("update you by", "hear from us by", "hear back by", "call you by")
OLD_TIME_WORDS = ("instead of", "not ", "was ", "from ", "originally", "promised", "than the", "rather than")


def _told_key(ro_id: int) -> str:
    return f"told:{ro_id}"


def record_told(ro_id: int, message_id: int, pickup_iso: str, db: Session) -> None:
    """When the manager sends a text, remember the pickup time it gave (whatever the wording)."""
    keep_told(ro_id, message_id, pickup_words(pickup_iso, _now().date()), db)


def keep_told(ro_id: int, message_id: int, words: str, db: Session) -> None:
    """Save what the customer was told as of this text (a reminder with no time keeps the last one)."""
    value = json.dumps({"message_id": message_id, "told": words})
    row = db.query(AppState).filter(AppState.key == _told_key(ro_id)).first()
    if row:
        row.value = value
    else:
        db.add(AppState(key=_told_key(ro_id), value=value))
    db.flush()


def _read_time(text: str) -> Optional[str]:
    """The pickup time in a text: 'ready at 2:15 PM', else the first time not marked as the old one."""
    hit = TOLD_RE.search(text)
    if hit and hit.group(2):
        return ("tomorrow " if hit.group(1) else "") + hit.group(2).upper()
    if hit:
        return "not today"
    for m in ANY_TIME_RE.finditer(text):
        before = text[max(0, m.start() - 20):m.start()].lower()
        if any(w in before for w in OLD_TIME_WORDS):
            continue
        if any(w in text[max(0, m.start() - 40):m.start()].lower() for w in NEWS_BY_WORDS):
            continue  # "we'll update you by 12:00 PM" is when she hears next, never a ready time
        t = re.sub(r"\s|\.", "", m.group(1)).upper()
        t = t[:-2] + " " + t[-2:]
        return ("tomorrow " if "tomorrow" in before else "") + t
    return None


def told_pickup(ro_id: int, db: Session) -> Optional[Dict[str, Any]]:
    """What the customer was last told, from the last text sent: a time, "tomorrow <time>", or "not today"."""
    m = db.query(Message).filter(Message.ro_id == ro_id).order_by(Message.id.desc()).first()
    if not m:
        return None
    row = db.query(AppState).filter(AppState.key == _told_key(ro_id)).first()
    saved = json.loads(row.value) if row else {}
    told = saved["told"] if saved.get("message_id") == m.id else _read_time(m.text or "")
    return {"told": told, "sent_at": m.sent_at.isoformat()}


def pickup_words(iso: str, today: date) -> str:
    """'2:15 PM' today, 'tomorrow 10:15 AM' tomorrow."""
    d = datetime.fromisoformat(iso)
    if d.date() == today:
        return fmt(d)
    if d.date() == today + timedelta(days=1):
        return f"tomorrow {fmt(d)}"
    return f"{d.strftime('%a')} {d.day} {d.strftime('%b')} {fmt(d)}"


def latest_schedule(store_id: int, db: Session) -> Optional[Schedule]:
    return db.query(Schedule).filter(Schedule.store_id == store_id).order_by(Schedule.id.desc()).first()


def _work(ro: RepairOrder, stall: Optional[Stall], db: Session) -> Tuple[bool, List[List[Any]]]:
    """
    Split a stuck job's parts into the booked job's own parts and the repairs found during it.
    Returns (booked job is missing a part, [[found-repair category, its part is missing], ...]).
    """
    if stall is None:
        return False, []
    job_cats = {c.lower() for c in parts_for_job(ro.job_type, db=db)}
    missing = set(stall.missing or [])
    own_missing = False
    extras: List[List[Any]] = []
    for pno in list(stall.missing or []) + list(stall.held or []):
        part = db.query(Part).filter(Part.part_no == pno).first()
        if not part:
            continue
        if part.category.lower() in job_cats:
            own_missing = own_missing or pno in missing
            continue
        row = next((e for e in extras if e[0] == part.category), None)
        if row is None:
            extras.append([part.category, pno in missing])
        elif pno in missing:
            row[1] = True
    return own_missing, extras


def _gather(store_id: int, now: datetime, db: Session, assume: Optional[Dict[int, Optional[datetime]]] = None) -> Dict[str, Any]:
    """
    Everything the scheduler needs, plus the facts the plan is explained with.

    Each repair order becomes one job per skill: the booked job, then each repair found during
    it (e.g. Sarah's brakes, then her water pump). The booked job carries on as soon as its own
    parts are on the shelf; a found repair waits for its part and runs after the booked job
    (same car). A job already under way is pinned where it is.
    """
    bays = db.query(Bay).filter(Bay.store_id == store_id).order_by(Bay.id).all()
    # Inactive technicians (they handed their jobs over) take no work until they're back
    techs = (db.query(Technician).filter(Technician.store_id == store_id, Technician.available.isnot(False))
             .order_by(Technician.id).all())
    active_ids = {t.id for t in techs}
    from workflow.handover import dropped_by

    ros = (
        db.query(RepairOrder)
        .filter(RepairOrder.store_id == store_id, RepairOrder.scheduled_date == _now().date(), RepairOrder.status.in_(OPEN_RO))
        .order_by(RepairOrder.promised_at, RepairOrder.id)
        .all()
    )
    prev = latest_schedule(store_id, db)
    prev_jobs = {(j.get("job_id") or f"{j['ro_id']}-0"): j for j in (prev.schedule.get("jobs", []) if prev else [])}
    overtime_slots = math.ceil(settings.OVERTIME_MINUTES / _slot())

    items = []
    for ro in ros:
        rows = (
            db.query(Stall)
            .filter(Stall.ro_id == ro.id, Stall.status.in_(("open", "sourced", "clear")))
            .order_by(Stall.id.desc())
            .all()
        )
        # A stall still waiting for a part wins over a later note that found everything on the shelf
        stall = next((r for r in rows if r.status != "clear"), rows[0] if rows else None)
        from trust.holds import shelf_extras, shelf_waiting

        if stall is not None and stall.status == "clear" and not shelf_extras(ro, stall, db):
            stall = None  # nothing found on this job any more
        # Found work whose part is on our shelf is planned, but tentative until the customer says yes
        shelf_ask = bool(stall is not None and shelf_waiting(ro, stall, db))
        own_missing, extras = _work(ro, stall, db)
        extra_cats = [c for c, _ in extras]
        arrival, live_plan = _arrival(ro, db) if stall is not None and stall.status == "sourced" else (None, None)
        tentative = bool(live_plan and (live_plan.chosen_option or {}).get("held")) or shelf_ask  # waiting for her yes
        if stall is not None and stall.status == "open":
            blocked = "Stuck: waiting for a fix to be approved"
        elif stall is not None and stall.status == "sourced" and arrival is None:
            blocked = "Part ordered: delivery time to confirm"
        else:
            blocked = None
        if assume and ro.id in assume:
            # Preview: as if the manager approved a fix whose part arrives at this time.
            arrival = assume[ro.id]
            blocked = None if arrival else "Part ordered: delivery time to confirm"
        booked_start = ro.starts_at or (ro.promised_at - timedelta(minutes=ro.duration_minutes))
        # Under way: in progress, or stuck after work had started (a note on a booking that
        # hasn't started yet doesn't make it under way).
        under_way = ro.status == "in_progress" or (
            ro.status == "stalled" and stall is not None and any(n.get("under_way") for n in (stall.notes or []))
        )
        decision = get_decision(ro.id, db)
        vehicle = _vehicle_label(db, ro.vin)
        from workflow.views import done_pieces

        done = done_pieces(ro.id, db)
        specs = [(ro.job_type.capitalize(), ro.job_type, ro.duration_minutes, own_missing)]
        for cat, miss in extras:
            minutes = settings.ADDED_LABOR_MINUTES.get(cat, settings.DEFAULT_ADDED_LABOR_MINUTES)
            specs.append((cat.capitalize(), _job_type_for(cat, db), minutes, miss))

        # Whoever handed this car over today doesn't get it back; the car keeps its bay
        not_these = dropped_by(ro.id, db)
        booked_tech = ro.tech_id if ro.tech_id in active_ids and ro.tech_id not in not_these else None
        before = None
        for idx, (label, skill, minutes, missing) in enumerate(specs):
            job_id = f"{ro.id}-{idx}"
            item = {
                "ro": ro,
                "stall": stall,
                "idx": idx,
                "key": ro.id * 10 + idx,
                "job_id": job_id,
                "label": label,
                "ro_label": _label(ro, extra_cats),
                "extra": extra_cats,
                "vehicle": vehicle,
                "skills": {skill} if skill else set(),
                "minutes": minutes,
                "booked": (ro.bay_id, booked_tech, booked_start, ro.promised_at) if idx == 0 else (ro.bay_id, booked_tech, None, None),
                "exclude_techs": set(not_these),
                # The same job in the last plan (matched by label too: a new find can shift the numbering)
                "prev": prev_jobs.get(job_id) if (prev_jobs.get(job_id) or {}).get("label") in (None, label) else None,
                "after": before["key"] if before else None,
                "after_id": before["job_id"] if before else None,
                "overtime": overtime_slots if decision and decision.get("choice") == "overtime" else 0,
                "decision": decision,
                "state": "planned",
                # A booked job (or the first piece left, if it was finished before) never starts before the car's booked
                # time; the pieces after it follow it
                "earliest": max(now, ro.starts_at) if before is None and ro.starts_at else now,
                "fixed": None,
                "arrival": None,
                "waiting_reason": None,
                "tentative": tentative and idx > 0,
            }
            if missing and blocked:
                item["state"], item["waiting_reason"] = "waiting", blocked
            elif missing and arrival is not None:
                item["state"], item["arrival"], item["earliest"] = "part_coming", arrival, max(item["earliest"], arrival)
            elif before is not None and before["state"] == "waiting":
                item["state"], item["waiting_reason"] = "waiting", before["waiting_reason"]
            if item["state"] != "waiting":
                p = item["prev"]
                p_start = datetime.fromisoformat(p["start"]) if p and p.get("start") else None
                handed_over = bool(p and (p.get("tech_id") not in active_ids or p.get("tech_id") in not_these))
                if p_start and p_start < now and p.get("bay_id") and not handed_over and (
                        item["arrival"] is None or item["arrival"] <= p_start):
                    item["state"] = "fixed"  # already started under the previous plan
                    item["fixed"] = (p["bay_id"], p["tech_id"], p_start)
                elif idx == 0 and not missing and under_way and ro.bay_id and booked_tech and (
                        ro.status == "in_progress" or not (p_start and p_start >= now)):
                    # In progress: the car is in its bay with its technician, whatever the plan said.
                    # (A stalled job the last plan moved to start later hasn't begun: it isn't pinned.)
                    item["state"] = "fixed"  # under way: it stays in its bay with its technician
                    item["fixed"] = (ro.bay_id, booked_tech, min(booked_start, floor_slot(now)))
            finished = done.get(idx)
            if finished and item["state"] != "waiting":
                _finish(item, datetime.fromisoformat(finished["at"]))
                if item["state"] != "fixed":
                    # Finished, and never on this plan (the car was off it since, e.g. home for a part): nothing to plan
                    continue
            items.append(item)
            before = item
    _unpin_clashes(items)
    return {"bays": bays, "techs": techs, "items": items, "prev": prev}


def _finish(item: Dict[str, Any], at: datetime) -> None:
    """
    The technician said this piece is done: it stays where it was, and ends at the slot it was
    finished in, so whatever comes after it on the car (or for them) can start straight away.
    """
    p = item["prev"]
    if item["fixed"]:
        bay, tech, start = item["fixed"]
    elif p and p.get("start") and p.get("bay_id"):
        bay, tech, start = p["bay_id"], p["tech_id"], datetime.fromisoformat(p["start"])
    else:
        return  # never placed: nothing to shorten
    start = min(start, floor_slot(at))
    slots = max(1, math.ceil((at - start).total_seconds() / 60 / _slot()))
    item["state"], item["fixed"], item["minutes"], item["done_at"] = "fixed", (bay, tech, start), slots * _slot(), at


def _unpin_clashes(items: List[Dict[str, Any]]) -> None:
    """
    Two pinned jobs must never share a bay or a technician at the same time. If they would (a job
    marked under way in its booked bay while the last plan put another job there), the one that
    starts later is no longer pinned and the solver places it.
    """
    taken: Dict[Tuple[str, Any], List[Tuple[datetime, datetime]]] = {}
    for item in sorted((i for i in items if i["state"] == "fixed" and i["fixed"]), key=lambda i: i["fixed"][2]):
        bay, tech, start = item["fixed"]
        end = start + timedelta(minutes=item["minutes"])
        spans = [taken.get(("bay", bay), []), taken.get(("tech", tech), [])]
        if any(s < end and start < e for group in spans for s, e in group):
            item["state"], item["fixed"] = "planned", None
            continue
        taken.setdefault(("bay", bay), []).append((start, end))
        taken.setdefault(("tech", tech), []).append((start, end))


def _job_out(item, placement, base, bays_by_id, techs_by_id) -> Dict[str, Any]:
    ro = item["ro"]
    start = base + timedelta(minutes=placement.start * _slot())
    end = base + timedelta(minutes=placement.end * _slot())
    p = item["prev"]
    was_bay, was_tech, was_start, was_end = (
        (p["bay_id"], p["tech_id"], datetime.fromisoformat(p["start"]), datetime.fromisoformat(p["end"]))
        if p and p.get("start")
        else item["booked"]
    )
    return {
        "job_id": item["job_id"],
        "idx": item["idx"],
        "after": item["after_id"],
        "ro_id": ro.id,
        "customer": ro.customer_name,
        "vehicle": item["vehicle"],
        "job_type": ro.job_type,
        "label": item["label"],
        "ro_label": item["ro_label"],
        "skill": sorted(item["skills"])[0] if item["skills"] else None,
        "extra": item["extra"],
        "state": item["state"],
        "bay_id": placement.bay,
        "bay": bays_by_id.get(placement.bay, ""),
        "tech_id": placement.tech,
        "tech": techs_by_id.get(placement.tech, ""),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "minutes": item["minutes"],
        "overtime": bool(item["overtime"]),
        "promised_at": ro.promised_at.isoformat(),
        "pickup_at": None,  # set per repair order once all its jobs are placed
        "last": False,
        "late_minutes": 0,
        "part_arrives_at": item["arrival"].isoformat() if item["arrival"] else None,
        "tentative": item.get("tentative", False),  # only happens if the customer approves
        "done_at": item["done_at"].isoformat() if item.get("done_at") else None,
        "moved_bay": was_bay is not None and placement.bay != was_bay,
        "moved_time": was_start is not None and start != was_start,
        "was": {
            "bay_id": was_bay,
            "bay": bays_by_id.get(was_bay, "") if was_bay else "",
            "tech_id": was_tech,
            "tech": techs_by_id.get(was_tech, "") if was_tech else "",
            "start": was_start.isoformat() if was_start else None,
            "end": was_end.isoformat() if was_end else None,
        },
    }


def _eta_words(hours: float) -> str:
    from source.options import _hours

    return _hours(hours).replace("about ", "")


def _busy_until(c: Dict[str, Any], jobs: List[Dict[str, Any]], now: datetime) -> Optional[str]:
    """What holds a job back until its start: its technician (or its bay) is on another car until then."""
    dt = datetime.fromisoformat
    start = dt(c["start"])
    before = [j for j in jobs if j is not c and j["ro_id"] != c["ro_id"] and now < dt(j["end"]) <= start
              and (j["tech_id"] == c["tech_id"] or j["bay_id"] == c["bay_id"])]
    if not before:
        return None
    j = max(before, key=lambda x: x["end"])
    on = f"{possessive(j['customer'])} {job_name(j['label'], 0)} until {fmt(dt(j['end']))}"
    if j["tech_id"] == c["tech_id"]:
        return f"{c['tech']} is free (on {on})"
    return f"{c['bay']} is free (it has {on})"


def _changes(
    jobs: List[Dict[str, Any]],
    waiting,
    unscheduled,
    tomorrow,
    crew: Dict[int, Tuple[int, int]],
    now: datetime,
    focus_ro: Optional[int] = None,
) -> List[str]:
    """
    What changed, in plain words. The repair order that triggered the re-plan comes first, and
    within that the worst outcome first (doesn't fit today, then late). Short, no repeats.
    """
    lines: List[Tuple[int, int, str]] = []  # (ro_id, rank, text); rank 0 = not today, 1 = late, 2 = waiting, 3 = other
    crew_pairs = set(crew.values())
    dt = datetime.fromisoformat
    by_ro: Dict[int, List[Dict[str, Any]]] = {}
    for j in sorted(jobs, key=lambda x: x["start"]):
        by_ro.setdefault(j["ro_id"], []).append(j)

    for ro_id, js in by_ro.items():
        coming = [j for j in js if j["state"] == "part_coming"]
        if not coming:
            continue
        if ro_id != focus_ro and not any(j["moved_time"] or j["moved_bay"] for j in js):
            continue  # unchanged by this re-plan: it isn't news
        who = possessive(js[0]["customer"], True)
        a = next((j for j in js if j["idx"] == 0), None)
        bits = []
        if a and a["state"] != "part_coming":
            if dt(a["start"]) <= now:
                bits.append(f"{who} {job_name(a['label'], 0)} carries on now in {a['bay']} with {a['tech']}, until {fmt(dt(a['end']))}")
            else:
                bits.append(f"{who} {job_name(a['label'], 0)}: {fmt_range(dt(a['start']), dt(a['end']))}, {a['bay']}, {a['tech']}")
        for c in coming:
            arr = dt(c["part_arrives_at"])
            # A held part isn't shipped yet: no clock time until the customer says yes
            if c.get("tentative"):
                eta = (arr - now).total_seconds() / 3600 if arr > now else 0
                arrives = (f"the part arrives about {_eta_words(eta)} after {js[0]['customer']} approves" if eta
                           else f"the part ships once {js[0]['customer']} approves")
            elif arr <= now:
                arrives = "the part is already here"
            elif (arr - now).total_seconds() < 120:
                arrives = "the part arrives in under a minute"
            else:
                arrives = f"the part arrives at {fmt(arr)}"
            if c["idx"] == 0:
                head = f"{who} {job_name(c['label'], 0)} restarts at {fmt(dt(c['start']))} in {c['bay']}"
                # Why not sooner: whoever has the technician or the bay until then
                busy = _busy_until(c, jobs, now)
                if busy and dt(c["start"]) > ceil_slot(max(arr, now)):
                    bits.append(f"{head}, when {busy}; {arrives}")
                elif arr > now and not c.get("tentative"):
                    bits.append(f"{head}, after {arrives}")
                else:
                    bits.append(f"{head} ({arrives})")
                continue
            only = c.get("only_one")
            where = (f" in {c['bay']}" if not a or c["bay_id"] != a["bay_id"] else "") + (
                f" with {c['tech']}, the only technician who does {_plural(c['label'])}" if only
                else f" with {c['tech']}" if not a or c["tech_id"] != a["tech_id"] else "")
            ready_from = max(dt(c["part_arrives_at"]), dt(a["end"]) if a else now)
            if dt(c["start"]) > ceil_slot(ready_from):
                why = f" ({'the earliest ' + c['tech'] + ' is free; ' if only else 'when ' + c['tech'] + ' is free; '}{arrives})"
            elif a and dt(a["end"]) >= dt(c["part_arrives_at"]):
                why = f", once the {job_name(a['label'], 0)} is done ({arrives})"
            else:
                why = f", after the part arrives" + (f" ({arrives})" if c.get("tentative") or arr - now < timedelta(minutes=2) else f" at {fmt(arr)}")
            text = f"the {job_name(c['label'], 1)} starts at {fmt(dt(c['start']))}{where}{why}"
            bits.append(text if bits else text[0].upper() + text[1:])
        sentence = "; ".join(bits) + "."
        pickup = js[0].get("pickup_at")
        late = False
        if pickup:
            late = dt(pickup) > dt(js[0]["promised_at"])
            sentence += f" Ready {fmt(dt(pickup))}" + (f" (promised {fmt(dt(js[0]['promised_at']))})." if late else ", on time.")
        lines.append((ro_id, 1 if late else 3, sentence))

    said_crew = set()
    for j in jobs:
        pair = (j["bay_id"], j["tech_id"])
        if j["state"] == "planned" and pair in crew_pairs and j["moved_bay"]:
            span = fmt_range(dt(j["start"]), dt(j["end"]))
            name = job_name(j["label"], j["idx"])
            if pair in said_crew:
                lines.append((j["ro_id"], 3, f"{possessive(j['customer'], True)} {name} also moves into {j['bay']}, {span}."))
            else:
                lines.append((j["ro_id"], 3, f"{possessive(j['customer'], True)} {name} moves into {j['bay']} with {j['tech']}, {span}, so {j['tech']} keeps working."))
                said_crew.add(pair)
    for j in jobs:
        crew_move = (j["bay_id"], j["tech_id"]) in crew_pairs and j["moved_bay"]
        # Only what someone would notice: a new bay, or a job now finishing later than before.
        # Jobs pulled earlier are the plan working as intended and stay off this list.
        pushed_later = j["moved_time"] and j["was"]["end"] and dt(j["end"]) > dt(j["was"]["end"])
        if j["state"] == "planned" and not crew_move and (j["moved_bay"] or pushed_later):
            was = f" (was {j['was']['bay']})" if j["moved_bay"] and j["was"]["bay"] else ""
            rank = 1 if j["late_minutes"] > 0 else 3
            lines.append((j["ro_id"], rank, f"{possessive(j['customer'], True)} {job_name(j['label'], j['idx'])}: "
                          f"{fmt_range(dt(j['start']), dt(j['end']))}, {j['bay']}{was}, {j['tech']}."))
    for w in waiting:
        lines.append((w["ro_id"], 2, f"{possessive(w['customer'], True)} {job_name(w['label'], w['idx'])} is not planned yet. {w['reason']}."))
    for u in unscheduled:
        lines.append((u["ro_id"], 0, f"{possessive(u['customer'], True)} {u['job_name']} doesn't fit today: {u['reason']}."))
    for t in tomorrow:
        lines.append((t["ro_id"], 1, f"{possessive(t['customer'], True)} car finishes tomorrow: ready {pickup_words(t['ready_at'], now.date())}."))

    lines.sort(key=lambda x: (x[0] != focus_ro, x[1]))  # stable: same order as above within a rank
    out: List[str] = []
    for _ro, _rank, text in lines:
        if text not in out:
            out.append(text)
    return out


def _plural(label: str) -> str:
    """'Alternator' -> 'alternators', 'Battery' -> 'batteries', 'Brake job' -> 'brake jobs'."""
    word = label.lower()
    return word[:-1] + "ies" if word.endswith("y") else word if word.endswith("s") else word + "s"


def _why_not(item: Dict[str, Any], solver_reason: str, techs: List[Technician]) -> str:
    skilled = [t.name for t in techs if item["skills"] <= set(t.skills or [])]
    reason = solver_reason
    if "fit" in solver_reason and skilled:
        who = skilled[0] if len(skilled) == 1 else " and ".join(skilled)
        reason = (
            f"only {who} can do it, and {who}'s day is full"
            if len(skilled) == 1
            else f"only {who} can do it, and both their days are full"
            if len(skilled) == 2
            else "every technician who can do it is booked until the end of the day"
        )
    elif "day ends" in solver_reason and skilled:
        who = skilled[0] if len(skilled) == 1 else "anyone who can do it"
        reason = f"the part arrives too late to finish before {who}'s day ends" if len(skilled) == 1 else \
            "the part arrives too late to finish before the end of the day"
    if item["overtime"]:
        reason = f"even with {settings.OVERTIME_MINUTES // 60} hours of overtime, {reason}"
    return reason


def build(
    store_id: int,
    db: Session,
    reason: str,
    now: Optional[datetime] = None,
    solve_it: bool = True,
    focus_ro: Optional[int] = None,
    assume: Optional[Dict[int, Optional[datetime]]] = None,
    free_tech: Optional[int] = None,
    fresh_ro: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Compute a plan for the store. With solve_it=False it describes the plan as booked.
    `free_tech` finished early: their cars still to start may change bay freely, so they don't sit idle.
    `assume` ({ro_id: part arrival}) previews the day as if those fixes were approved; nothing is saved.
    `fresh_ro`: this car's part just arrived. Its work starts as soon as any skilled technician is free,
    not when the one who had it is (it isn't held to the bay and technician the last plan gave it).
    """
    now = now or _now()
    data = _gather(store_id, now, db, assume)
    bays, techs, items = data["bays"], data["techs"], data["items"]
    bays_by_id = {b.id: b.name for b in bays}
    techs_by_id = {t.id: t.name for t in techs}

    windows = {t.id: shift_window(t, now) for t in techs}
    starts = [now] + [w[0] for w in windows.values()] + [it["fixed"][2] for it in items if it["fixed"]]
    starts += [it["booked"][2] for it in items if not solve_it and it["booked"][2]]
    base = floor_slot(min(starts))
    overtime = timedelta(minutes=max([it["overtime"] for it in items] + [0]) * _slot())
    ends = [w[1] + overtime for w in windows.values()] + [it["ro"].promised_at for it in items]
    horizon_dt = ceil_slot(max(ends + [now + timedelta(hours=1)]))
    to_slot = lambda dt: int((dt - base).total_seconds() // 60) // _slot()  # noqa: E731
    to_slot_up = lambda dt: math.ceil((dt - base).total_seconds() / 60 / _slot())  # noqa: E731
    horizon = to_slot_up(horizon_dt)

    # While a booked job waits for its own part, its bay and technician can take other work together.
    crew: Dict[int, Tuple[int, int]] = {}
    for it in items:
        if it["idx"] == 0 and it["state"] == "part_coming" and it["booked"][0] and it["booked"][1]:
            crew[it["ro"].id] = (it["booked"][0], it["booked"][1])

    plannable = [it for it in items if it["state"] != "waiting"]
    placements, unscheduled_reasons, status, ms = {}, {}, "BOOKED", 0
    checked, violations, check_ms = False, [], 0.0  # the day as booked isn't a solver plan: nothing to check
    if solve_it:
        told_cache: Dict[int, Optional[Dict[str, Any]]] = {}
        jobs = []
        for it in plannable:
            ro = it["ro"]
            if ro.id not in told_cache:
                told_cache[ro.id] = told_pickup(ro.id, db)
            t = told_cache[ro.id]
            fixed = None
            if it["fixed"]:
                fb, ft, fs = it["fixed"]
                fixed = (fb, ft, to_slot(fs))
            jobs.append(
                Job(
                    key=it["key"],
                    duration=math.ceil(it["minutes"] / _slot()),
                    earliest=to_slot_up(it["earliest"]),
                    skills=it["skills"],
                    promised=to_slot(ro.promised_at),
                    booked_bay=it["booked"][0],
                    booked_tech=it["booked"][1],
                    fixed=fixed,
                    # Only a customer told a time today holds a slot; "not today" or "tomorrow" isn't a promise for today.
                    told=bool(t and t["told"] and t["told"] != "not today" and not t["told"].startswith("tomorrow")),
                    after=it["after"],
                    overtime=it["overtime"],
                    # Where it was last planned, or booked if it hasn't been re-planned yet
                    prev_bay=None if (free_tech is not None and not it["fixed"] and ((it["prev"] or {}).get("tech_id") or it["booked"][1]) == free_tech)
                    or (fresh_ro is not None and ro.id == fresh_ro and not it["fixed"])
                    else (it["prev"] or {}).get("bay_id") or it["booked"][0],
                    prev_tech=None if fresh_ro is not None and ro.id == fresh_ro and not it["fixed"]
                    else (it["prev"] or {}).get("tech_id") or it["booked"][1],
                    exclude_techs=it["exclude_techs"],
                )
            )
        # Each technician's home bay: where their job under way is, else where most of their bookings are.
        home: Dict[int, int] = {}
        for it in items:
            if it["fixed"]:
                home.setdefault(it["fixed"][1], it["fixed"][0])
        for t in techs:
            if t.id not in home:
                bays_booked = [it["booked"][0] for it in items if it["idx"] == 0 and it["booked"][1] == t.id and it["booked"][0]]
                if bays_booked:
                    home[t.id] = max(set(bays_booked), key=bays_booked.count)
        tech_objs = [
            Tech(
                t.id,
                set(t.skills or []),
                max(0, to_slot_up(windows[t.id][0])),
                min(horizon, to_slot(windows[t.id][1])),
                home_bay=home.get(t.id),
            )
            for t in techs
        ]
        res = solve(
            jobs,
            [b.id for b in bays],
            tech_objs,
            horizon,
            crew_bonus=list(crew.values()),
            time_limit=settings.SOLVER_TIME_LIMIT_SECONDS,
        )
        placements, unscheduled_reasons, status, ms = res.placements, res.unscheduled, res.status, res.wall_ms
        # An independent check of the solver's answer against the rules it was given. It never
        # changes the plan; a broken rule is logged and written to the decision log.
        t0 = time.perf_counter()
        problems = check_result(jobs, [b.id for b in bays], tech_objs, horizon, res)
        check_ms = round((time.perf_counter() - t0) * 1000, 2)
        checked = True
        violations = [p.as_dict() for p in problems]
        if problems:
            _report_violations(store_id, reason, status, violations, db)
    else:
        from replan.scheduler import Placement

        for it in plannable:
            bay, tech, bstart, bend = it["booked"]
            if bay and tech and bstart:
                placements[it["key"]] = Placement(bay, tech, to_slot(bstart), to_slot_up(bend))

    # Per repair order: the car is ready 15 minutes after its last job (or at its promised time, if the
    # job ends by then), if all its jobs fit today.
    jobs_out: List[Dict[str, Any]] = []
    unscheduled: List[Dict[str, Any]] = []
    tomorrow: List[Dict[str, Any]] = []
    pickups: Dict[str, str] = {}
    by_ro: Dict[int, List[Dict[str, Any]]] = {}
    for it in items:
        by_ro.setdefault(it["ro"].id, []).append(it)
    for ro_id, its in by_ro.items():
        ro = its[0]["ro"]
        outs = [_job_out(it, placements[it["key"]], base, bays_by_id, techs_by_id) for it in its if it["key"] in placements]
        not_today = [it for it in its if it["state"] != "waiting" and it["key"] not in placements]
        waiting_any = any(it["state"] == "waiting" for it in its)
        if outs and not not_today and not waiting_any:
            last = max(outs, key=lambda o: o["end"])
            end = datetime.fromisoformat(last["end"])
            pickup = end + timedelta(minutes=settings.PICKUP_BUFFER_MINUTES)
            promised = ro.promised_at
            if promised and end <= promised < pickup:
                pickup = promised  # finished by the promised time: handed over then, not late by the buffer
            pickups[str(ro_id)] = pickup.isoformat()
            for o in outs:
                o["pickup_at"] = pickup.isoformat()
            last["last"] = True
            last["late_minutes"] = max(0, int((datetime.fromisoformat(last["end"]) - ro.promised_at).total_seconds() // 60))
        jobs_out += outs
        if not_today:
            first = not_today[0]
            dec = first["decision"]
            if dec and dec.get("choice") == "tomorrow" and dec.get("ready_at"):
                tomorrow.append(
                    {"ro_id": ro.id, "customer": ro.customer_name, "label": first["ro_label"], "vehicle": first["vehicle"],
                     "ready_at": dec["ready_at"], "promised_at": ro.promised_at.isoformat()}
                )
                pickups[str(ro_id)] = dec["ready_at"]
            else:
                unscheduled.append(
                    {
                        "ro_id": ro.id,
                        "job_id": first["job_id"],
                        "customer": ro.customer_name,
                        "label": first["ro_label"],
                        "job_label": first["label"],
                        "job_name": job_name(first["label"], first["idx"]),
                        "reason": _why_not(first, unscheduled_reasons.get(first["key"], "no bay or technician booked"), techs),
                        "promised_at": ro.promised_at.isoformat(),
                        "vehicle": first["vehicle"],
                        "extra": first["extra"],
                        "skills": sorted(set().union(*(it["skills"] for it in not_today))),
                        "minutes": sum(it["minutes"] for it in not_today),
                        "overtime_tried": bool(first["overtime"]),
                    }
                )
    waiting = [
        {
            "ro_id": it["ro"].id,
            "job_id": it["job_id"],
            "idx": it["idx"],
            "customer": it["ro"].customer_name,
            "vehicle": it["vehicle"],
            "label": it["label"],
            "ro_label": it["ro_label"],
            "bay": bays_by_id.get(it["booked"][0], ""),
            "promised_at": it["ro"].promised_at.isoformat(),
            "reason": it["waiting_reason"],
        }
        for it in items
        if it["state"] == "waiting"
    ]
    for j in jobs_out:
        j["only_one"] = bool(j.get("skill")) and sum(1 for t in techs if j["skill"] in (t.skills or [])) == 1
    jobs_out.sort(key=lambda j: (j["bay_id"] or 0, j["start"] or ""))
    # What to show: from the hour before the first job (or now) to the hour after the last pickup today.
    starts = [now] + [datetime.fromisoformat(j["start"]) for j in jobs_out if j["state"] == "fixed"]
    view_start = floor_slot(min(starts))
    ends = [now] + [datetime.fromisoformat(j["end"]) + timedelta(minutes=settings.PICKUP_BUFFER_MINUTES) for j in jobs_out]
    view_end = max(ends).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    return {
        "store_id": store_id,
        "reason": reason,
        "created_at": datetime.utcnow().isoformat() + "Z",
        "now": now.isoformat(),
        "window_start": base.isoformat(),
        "window_end": horizon_dt.isoformat(),
        "view_start": view_start.isoformat(),
        "view_end": view_end.isoformat(),
        "slot_minutes": _slot(),
        "bays": [{"id": b.id, "name": b.name} for b in bays],
        "techs": [
            {"id": t.id, "name": t.name, "shift_start": windows[t.id][0].isoformat(), "shift_end": windows[t.id][1].isoformat()}
            for t in techs
        ],
        "jobs": jobs_out,
        "waiting": waiting,
        "unscheduled": unscheduled,
        "tomorrow": tomorrow,
        "pickups": pickups,
        "focus_ro": focus_ro,
        "changes": _changes(jobs_out, waiting, unscheduled, tomorrow, crew, now, focus_ro) if solve_it else [],
        "solver": {"status": status, "ms": ms, "check_ms": check_ms},
        # The independent plan check (replan/validate.py): true once run; violations is empty normally
        "checked": checked,
        "violations": violations,
    }


def _report_violations(store_id: int, reason: str, status: str, violations: List[Dict[str, Any]], db: Session) -> None:
    """A solver plan broke a rule: say so loudly in the server log and in the decision log."""
    from trust.audit import AGENT, audit

    log.error("Plan check for store %s (%s, solver %s) found %d violation(s): %s",
              store_id, reason, status, len(violations), "; ".join(v["message"] for v in violations))
    audit(db, AGENT, "plan_check_failed",
          {"store_id": store_id, "plan_reason": reason, "solver_status": status, "violations": violations},
          reason=f"The plan for this re-plan ({reason}) broke {len(violations)} scheduling rule(s); see violations.")


def _still_on_time(ro_id: int, pickup: datetime, db: Session) -> bool:
    """A moved pickup that is still no later than the promised time, nor than a time the customer
    was already texted, changes nothing they were told: nobody needs to call them."""
    ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id).first()
    if ro is None or (ro.promised_at and pickup > ro.promised_at):
        return False
    told = (told_pickup(ro_id, db) or {}).get("told")
    if not told:
        return True
    if told == "not today" or told.startswith("tomorrow"):
        return True  # today is sooner than what they were told
    try:
        told_at = datetime.combine(pickup.date(), datetime.strptime(told, "%I:%M %p").time())
    except ValueError:
        return False
    return pickup <= told_at


def knock_on(store_id: int, ro_id: int, arrival: Optional[datetime], db: Session) -> Dict[str, Any]:
    """
    What approving a fix for `ro_id` (part arriving at `arrival`) would do to everyone else's
    day: the plan is worked out with and without it, and every other customer whose pickup gets
    later, or who no longer fits today, is listed. Nothing is saved.
    """
    now = _now()
    before = build(store_id, db, "preview: as is", now=now)
    after = build(store_id, db, "preview: approved", now=now, focus_ro=ro_id, assume={ro_id: arrival})
    today = now.date()
    names: Dict[int, str] = {}
    for plan in (before, after):
        for x in plan["jobs"] + plan["unscheduled"] + plan["tomorrow"]:
            names[x["ro_id"]] = x["customer"]
    out_before = {u["ro_id"] for u in before["unscheduled"]}
    out_after = {u["ro_id"] for u in after["unscheduled"]}
    effects = []
    for other in sorted(names):
        if other == ro_id:
            continue
        was_iso = before["pickups"].get(str(other))
        now_iso = after["pickups"].get(str(other))
        if other in out_after and other not in out_before and was_iso:
            was = pickup_words(was_iso, today)
            effects.append({"ro_id": other, "customer": names[other], "was": was, "now": "not today",
                            "text": f"{possessive(names[other], True)} car would no longer be ready today (now {was})."})
        elif was_iso and now_iso and now_iso > was_iso:
            was, new = pickup_words(was_iso, today), pickup_words(now_iso, today)
            effects.append({"ro_id": other, "customer": names[other], "was": was, "now": new,
                            "text": f"This also moves {possessive(names[other])} pickup from {was} to {new}.",
                            "still_on_time": _still_on_time(other, datetime.fromisoformat(now_iso), db)})
    own = after["pickups"].get(str(ro_id))
    return {
        "pickup_at": own,
        "not_today": ro_id in out_after,
        "waiting": any(w["ro_id"] == ro_id for w in after["waiting"]),
        "effects": effects,
    }


def tomorrow_ready(ro: RepairOrder, entry: Dict[str, Any], db: Session) -> datetime:
    """
    When the car would be ready tomorrow: the first technician who can do the work that didn't
    fit starts it at the beginning of their shift (or when the part arrives, if later).
    """
    today = _now().date()
    noon = datetime.combine(today + timedelta(days=1), datetime.min.time()).replace(hour=12)
    techs = db.query(Technician).filter(Technician.store_id == ro.store_id).all()
    skills = set(entry.get("skills") or [])
    skilled = [t for t in techs if skills <= set(t.skills or [])] or techs
    start = min(shift_window(t, noon)[0] for t in skilled)
    arrival, _plan = _arrival(ro, db)
    if arrival and arrival > start:
        start = ceil_slot(arrival)
    return ceil_slot(start + timedelta(minutes=entry.get("minutes") or ro.duration_minutes)) + timedelta(
        minutes=settings.PICKUP_BUFFER_MINUTES
    )


def replan(
    store_id: int,
    reason: str,
    db: Session,
    plan: Optional[Plan] = None,
    commit: bool = True,
    now: Optional[datetime] = None,
    note: Optional[str] = None,
    focus_ro: Optional[int] = None,
    free_tech: Optional[int] = None,
    fresh_ro: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Re-plan the store's day and make it live: save it, move each job to its new bay and
    technician, and (after an approval) keep it on the approved plan too.
    """
    db.flush()  # the caller's pending changes (an approval, a no-show, a walk-in) must be visible to the plan
    schedule = build(store_id, db, reason, now=now, focus_ro=focus_ro, free_tech=free_tech, fresh_ro=fresh_ro)
    if note:
        schedule["changes"] = [note] + schedule["changes"]
    for j in schedule["jobs"]:
        # The repair order follows its booked job; a found repair done elsewhere doesn't move the car's booking.
        if j["state"] == "planned" and j["idx"] == 0 and j["bay_id"]:
            ro = db.query(RepairOrder).filter(RepairOrder.id == j["ro_id"]).first()
            ro.bay_id, ro.tech_id = j["bay_id"], j["tech_id"]
    db.add(Schedule(store_id=store_id, reason=reason, schedule=schedule))
    from workflow.notices import record as record_notices

    record_notices(store_id, schedule, reason, db, note=note, focus_ro=focus_ro)  # each technician whose job moved is told, and presses "Got it"
    from trust.auto_text import good_news

    good_news(schedule, db)  # answers a customer who just declined a repair
    from replan import spots

    spots.update(store_id, schedule, db, now=now)  # where each car stands now; anyone who must move one is told
    if plan is not None:
        plan.schedule = schedule
    if commit:
        db.commit()
    else:
        db.flush()
    return schedule


def with_told(schedule: Dict[str, Any], db: Session) -> Dict[str, Any]:
    """
    Add what each customer was last texted, and flag anyone whose time has since changed: a
    different pickup time, or a car that no longer fits today (the manager chooses what to do).
    """
    today = datetime.fromisoformat(schedule["now"]).date()
    cache: Dict[int, Optional[Dict[str, Any]]] = {}

    def told(ro_id: int):
        if ro_id not in cache:
            cache[ro_id] = told_pickup(ro_id, db)
        return cache[ro_id]

    names = {}
    for j in schedule.get("jobs", []):
        j["told"] = told(j["ro_id"])
        names[j["ro_id"]] = j["customer"]
    for t in schedule.get("tomorrow", []):
        t["told"] = told(t["ro_id"])
        names[t["ro_id"]] = t["customer"]
    # Cars whose time changed because of a repair found during the job: their customer must hear.
    changed = {j["ro_id"] for j in schedule.get("jobs", []) if j.get("idx") or j.get("state") == "part_coming"}
    changed |= {t["ro_id"] for t in schedule.get("tomorrow", [])}
    alerts = []
    for ro_key, pickup in schedule.get("pickups", {}).items():
        ro_id = int(ro_key)
        t = told(ro_id)
        now_words = pickup_words(pickup, today)
        if t and t["told"] and t["told"] != now_words:
            alerts.append({"ro_id": ro_id, "customer": names.get(ro_id, ""), "told": t["told"], "now": now_words})
        elif not (t and t["told"]) and ro_id in changed:
            alerts.append({"ro_id": ro_id, "customer": names.get(ro_id, ""), "told": None, "now": now_words})
    for u in schedule.get("unscheduled", []):
        t = told(u["ro_id"])
        u["told"] = t
        alerts.append(
            {
                "ro_id": u["ro_id"],
                "customer": u["customer"],
                "told": t["told"] if t else None,
                "now": "not today",
                "job": u.get("job_name") or u["label"].lower(),
                # The manager decides before anyone is texted: stay late, or finish tomorrow.
                "choices": ["tomorrow"] if u.get("overtime_tried") else ["overtime", "tomorrow"],
            }
        )
    schedule["alerts"] = alerts
    return schedule


def current(store_id: int, db: Session) -> Dict[str, Any]:
    """The live plan: the latest re-plan, or the day as booked if nothing has been re-planned."""
    latest = latest_schedule(store_id, db)
    if latest is None:
        # Saved the first time it's shown, so the next re-plan stays close to what everyone saw
        latest = Schedule(store_id=store_id, reason="booked", schedule=build(store_id, db, "booked", solve_it=False))
        db.add(latest)
        db.commit()
    schedule = dict(latest.schedule)
    schedule.setdefault("checked", False)  # a plan saved before the plan check existed
    schedule.setdefault("violations", [])
    # A job that got stuck after this plan was made is flagged, so the plan doesn't look wrong.
    stuck_now = {s.ro_id for s in db.query(Stall).filter(Stall.status == "open").all()}
    schedule["jobs"] = [{**j, "stuck_since_plan": j["ro_id"] in stuck_now} for j in schedule["jobs"]]
    schedule["unscheduled"] = [dict(u) for u in schedule.get("unscheduled", [])]
    schedule["tomorrow"] = [dict(t) for t in schedule.get("tomorrow", [])]
    from replan import spots

    schedule["spots"] = spots.live(store_id, schedule, db)  # where each car is: in a bay, or the waiting area
    return with_told(schedule, db)
