"""
Where each car is: in a bay, or out in the waiting area.

The planner (replan/scheduler.py) decides when each job runs and in which bay. This module decides
where the cars physically stand in between, with three rules:

  1. A car being worked on is in that job's bay.
  2. A car at the shop that is waiting (for a part, a decision, a technician) stays in a bay while
     one is free: a free bay never stands empty while a car waits outside it. It keeps the bay it is
     in; a car coming in gets its own bay if that's free, else the bay that stays free the longest.
  3. When a bay is needed for a job and no bay is free, the waiting car least likely to be worked
     on today goes out to the waiting area, even if it isn't the one in that bay (the more likely
     car moves over into the bay it frees). Most likely first: its next job is planned today (the
     sooner the likelier), a part is coming but the job doesn't fit today, a fix waits for a
     person's decision, a part is ordered with no delivery time, no source has the part at all.

A car leaves its bay early when a person decides so: the manager chose "Not today" or a loaner
(the car waits outside for the part), or "I'll get the part myself" and the part hasn't come
within BAY_HOLD_HOURS. Every move is a CarMove for the car's technician ("Done" once moved),
a phone notification, and a line in the activity the manager reads.

Nothing here changes the plan itself: bays are handed out in the plan's gaps.
"""
import json
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

import clock
from config import settings
from models import AppState, Bay, CarMove, RepairOrder, Stall, Technician, User
from trust.audit import AGENT, audit

LOOKAHEAD = timedelta(minutes=15)  # a job starting this soon needs its bay now
OUT_CHOICES = ("not_today", "loaner")  # the manager's choices that send the car out to wait for the part
AT_SHOP_STATUSES = ("in_progress", "stalled")

# Why a car is waiting, most likely to be worked on today first
RANK_PLANNED, RANK_NOT_TODAY, RANK_DECISION, RANK_NO_TIME, RANK_NO_SOURCE = range(5)
RANK_WORDS = {
    RANK_PLANNED: "its next job is planned for {time}",
    RANK_NOT_TODAY: "its work doesn't fit today",
    RANK_DECISION: "it waits for a decision on the fix",
    RANK_NO_TIME: "its part has no delivery time yet",
    RANK_NO_SOURCE: "no store or supplier has its part",
}


def _key(store_id: int) -> str:
    return f"car_spots:{store_id}"


def saved(store_id: int, db: Session) -> Optional[Dict[str, Any]]:
    row = db.query(AppState).filter(AppState.key == _key(store_id)).first()
    return json.loads(row.value) if row else None


def _save(store_id: int, value: Dict[str, Any], db: Session) -> None:
    row = db.query(AppState).filter(AppState.key == _key(store_id)).first()
    if row:
        row.value = json.dumps(value)
    else:
        db.add(AppState(key=_key(store_id), value=json.dumps(value)))
    db.flush()


def _dt(v: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(v) if v else None


def _t(d: Optional[datetime]) -> str:
    return d.strftime("%I:%M %p").lstrip("0") if d else ""


def _choice(ro_id: int, db: Session) -> Optional[Dict[str, Any]]:
    from source.no_source import state

    return state(ro_id, db)


def _hold_over(choice: Optional[Dict[str, Any]], now: datetime) -> bool:
    """'I'll get the part myself' and the part hasn't come within BAY_HOLD_HOURS."""
    if not choice or choice.get("choice") != "self" or not choice.get("at"):
        return False
    return now >= datetime.fromisoformat(choice["at"]) + timedelta(hours=settings.BAY_HOLD_HOURS)


def compute(store_id: int, schedule: Dict[str, Any], db: Session, now: Optional[datetime] = None,
            prev: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    """
    {ro_id (str): {where: bay|waiting_area, bay_id, bay, state, why, rank}} for every car at the shop
    that isn't ready for pickup. `prev` is the last answer, so a car keeps the bay it's in.
    """
    now = now or clock.now()
    prev = prev if prev is not None else ((saved(store_id, db) or {}).get("cars") or {})
    bays = db.query(Bay).filter(Bay.store_id == store_id).order_by(Bay.id).all()
    bay_name = {b.id: b.name for b in bays}
    jobs = schedule.get("jobs", [])
    by_ro: Dict[int, List[Dict[str, Any]]] = {}
    for j in jobs:
        by_ro.setdefault(j["ro_id"], []).append(j)
    waiting_ros = {w["ro_id"]: w for w in schedule.get("waiting", [])}
    unplanned = {u["ro_id"] for u in schedule.get("unscheduled", [])} | {t["ro_id"] for t in schedule.get("tomorrow", [])}

    # 1. Bays a job needs now (under way, or starting within the next quarter hour)
    busy: Dict[int, Dict[str, Any]] = {}
    for j in sorted(jobs, key=lambda x: x["start"]):
        start, end = _dt(j["start"]), _dt(j["end"])
        if j.get("bay_id") and start < now + LOOKAHEAD and end > now and j["bay_id"] not in busy:
            busy[j["bay_id"]] = j

    from source.no_source import wait_answer

    # Today's cars, and cars still here from an earlier day (waiting for a part)
    ros = (db.query(RepairOrder).filter(RepairOrder.store_id == store_id)
           .filter((RepairOrder.scheduled_date == now.date())
                   | ((RepairOrder.scheduled_date < now.date()) & RepairOrder.status.in_(AT_SHOP_STATUSES + ("parked",))))
           .all())
    stalls = {s.ro_id for s in db.query(Stall).filter(Stall.ro_id.in_([r.id for r in ros] or [0]),
                                                      Stall.status.in_(("open", "sourced", "clear", "parked"))).all()}
    out: Dict[str, Dict[str, Any]] = {}
    waiting: List[Tuple[Tuple[int, float], RepairOrder, Optional[str]]] = []
    for ro in ros:
        mine = by_ro.get(ro.id, [])
        working = next((busy[b] for b in busy if busy[b]["ro_id"] == ro.id), None)
        if working is not None:
            out[str(ro.id)] = {"where": "bay", "bay_id": working["bay_id"], "bay": bay_name.get(working["bay_id"], ""),
                               "state": "working", "why": "", "rank": -1}
            continue
        answer = (wait_answer(ro.id, db) or {}).get("answer")
        if answer == "home":
            continue  # the customer took the car home to wait for the part
        choice = _choice(ro.id, db)
        # "Leave it here", "Not today" (until she answers) or a loaner: the car waits outside for the part,
        # even once today's work on it is done
        kept = answer == "leave" or bool(choice and choice.get("choice") in OUT_CHOICES)
        if ro.status == "parked":
            # Off today's plan for a part nobody has: at the shop only if the car stayed (loaner, "Not today")
            if not (choice and choice.get("choice") in OUT_CHOICES + ("self",)):
                continue
        elif ro.status not in AT_SHOP_STATUSES + ("scheduled",) and not kept:
            continue
        ahead = [j for j in mine if _dt(j["end"]) > now]
        if mine and not ahead and ro.id not in waiting_ros and ro.id not in unplanned and not kept:
            continue  # all its work is done: it's ready for pickup, not in a bay
        first = min((_dt(j["start"]) for j in mine), default=None)
        here = (kept or ro.status in AT_SHOP_STATUSES or ro.status == "parked" or ro.id in stalls
                or (first is not None and first < now + LOOKAHEAD) or (ro.starts_at is not None and ro.starts_at <= now))
        if not here:
            continue  # not arrived yet
        forced = None
        if kept or (choice and choice.get("choice") in OUT_CHOICES):
            forced = "loaner" if choice and choice.get("choice") == "loaner" else "not_today"
        elif _hold_over(choice, now):
            forced = "hold_over"
        nxt = min(ahead, key=lambda j: j["start"]) if ahead else None
        if nxt is not None and ro.id not in waiting_ros:
            rank = (RANK_PLANNED, _dt(nxt["start"]).timestamp())
        elif choice is not None:
            rank = (RANK_NO_SOURCE, 0.0)
        elif ro.id in unplanned:
            rank = (RANK_NOT_TODAY, 0.0)
        elif ro.id in waiting_ros and "delivery time" in (waiting_ros[ro.id].get("reason") or ""):
            rank = (RANK_NO_TIME, 0.0)
        elif ro.id in waiting_ros:
            rank = (RANK_DECISION, 0.0)
        else:
            rank = (RANK_PLANNED, _dt(nxt["start"]).timestamp() if nxt else 0.0)
        waiting.append((rank, ro, forced))

    # 2. Free bays go to the waiting cars, most likely to be worked on first
    free = [b.id for b in bays if b.id not in busy]

    def free_for(b: int) -> datetime:
        later = [_dt(j["start"]) for j in jobs if j.get("bay_id") == b and _dt(j["start"]) >= now]
        return min(later) if later else datetime.max

    waiting.sort(key=lambda x: (x[0], x[1].id))
    staying = [(rank, ro) for rank, ro, forced in waiting if not forced]
    # As many cars as there are free bays keep a bay, the most likely to be worked on today first
    winners = staying[:len(free)]
    place: Dict[int, int] = {}
    for rank, ro in winners:  # a car stays in the bay it's in
        was = (prev.get(str(ro.id)) or {}).get("bay_id")
        if was in free and was not in place.values():
            place[ro.id] = was
    for rank, ro in winners:  # the others: their own bay if it's free, else the bay free the longest
        if ro.id in place:
            continue
        left = [b for b in free if b not in place.values()]
        own = ro.bay_id if ro.bay_id in left else None
        place[ro.id] = own if own is not None else max(left, key=lambda b: (free_for(b), -b))
    for rank, ro, forced in waiting:
        k = str(ro.id)
        why = RANK_WORDS[rank[0]]
        if rank[0] == RANK_PLANNED and rank[1]:
            why = why.format(time=_t(datetime.fromtimestamp(rank[1])))
        base = {"rank": rank[0], "why": why}
        if forced:
            out[k] = {"where": "waiting_area", "bay_id": None, "bay": "", "state": forced, **base}
        elif ro.id in place:
            out[k] = {"where": "bay", "bay_id": place[ro.id], "bay": bay_name.get(place[ro.id], ""), "state": "held", **base}
        else:
            out[k] = {"where": "waiting_area", "bay_id": None, "bay": "", "state": "no_bay", **base}
    return out


def _who_needs(bay_id: int, schedule: Dict[str, Any], now: datetime) -> Optional[Dict[str, Any]]:
    for j in sorted(schedule.get("jobs", []), key=lambda x: x["start"]):
        if j.get("bay_id") == bay_id and _dt(j["start"]) < now + LOOKAHEAD and _dt(j["end"]) > now:
            return j
    return None


def _reason(k: str, was: Dict[str, Any], now_spot: Dict[str, Any], cars: Dict[str, Dict[str, Any]],
            schedule: Dict[str, Any], now: datetime, names: Dict[int, str]) -> str:
    state = now_spot["state"]
    if state == "not_today":
        return "The manager chose Not today: it waits outside for the part."
    if state == "loaner":
        return "The customer has a loaner: the car waits outside for the part."
    if state == "hold_over":
        return f"It has kept the bay {settings.BAY_HOLD_HOURS:g} hours and the part hasn't come."
    need = _who_needs(was["bay_id"], schedule, now) if was.get("bay_id") else None
    if need is not None and need["ro_id"] != int(k):
        return (f"{was['bay']} is needed for {need['customer']}'s {need['label'].lower()} at {_t(_dt(need['start']))}, "
                f"and this car is the least likely to be worked on today ({now_spot['why']}).")
    took = next((ok for ok, s in cars.items() if ok != k and s.get("bay_id") == was.get("bay_id") and s["where"] == "bay"), None)
    if took is not None:
        return (f"{names.get(int(took), 'Another')}'s car is more likely to be worked on today, and no bay is free. "
                f"This car {now_spot['why']}.")
    return f"No bay is free. This car {now_spot['why']}."


def update(store_id: int, schedule: Dict[str, Any], db: Session, now: Optional[datetime] = None) -> List[CarMove]:
    """Work out where every car is now, and tell people about each car that has to move."""
    now = now or clock.now()
    before = saved(store_id, db)
    prev = (before or {}).get("cars") or {}
    cars = compute(store_id, schedule, db, now=now, prev=prev)
    _save(store_id, {"at": now.isoformat(), "cars": {k: {"bay_id": v["bay_id"], "where": v["where"]} for k, v in cars.items()}}, db)
    if before is None:
        return []  # first look at the floor: nothing moved
    ros = {r.id: r for r in db.query(RepairOrder).filter(RepairOrder.id.in_([int(k) for k in cars] or [0])).all()}
    names = {r.id: r.customer_name for r in ros.values()}
    moves: List[CarMove] = []
    for k, spot in cars.items():
        was = prev.get(k)
        if was is None or spot["state"] == "working":
            continue  # just arrived, or its own job moved it (the plan notice says where)
        old_bay, new_bay = was.get("bay_id"), spot["bay_id"]
        if old_bay == new_bay:
            continue
        ro = ros.get(int(k))
        if ro is None:
            continue
        bays = {b.id: b.name for b in db.query(Bay).filter(Bay.store_id == store_id).all()}
        from_name, to_name = bays.get(old_bay) if old_bay else None, bays.get(new_bay) if new_bay else None
        if new_bay is None:
            why = _reason(k, {"bay_id": old_bay, "bay": from_name}, spot, cars, schedule, now, names)
            line = f"Move {ro.customer_name}'s car (RO #{ro.id}) out of {from_name} to the waiting area. {why}"
        elif old_bay is None:
            why = f"{to_name} is free, so the car waits in a bay, not outside."
            line = f"Bring {ro.customer_name}'s car (RO #{ro.id}) into {to_name}. {why}"
        else:
            why = _reason(k, {"bay_id": old_bay, "bay": from_name}, spot, cars, schedule, now, names)
            line = f"Move {ro.customer_name}'s car (RO #{ro.id}) from {from_name} to {to_name}. {why}"
        mv = CarMove(store_id=store_id, ro_id=ro.id, tech_id=ro.tech_id, from_bay=from_name, to_bay=to_name,
                     reason=why, created_at=now)
        db.add(mv)
        moves.append(mv)
        audit(db, AGENT, "car_moved", {"ro_id": ro.id, "store_id": store_id, "from": from_name, "to": to_name}, line)
    db.flush()
    _tell(moves, db)
    return moves


def _tell(moves: List[CarMove], db: Session) -> None:
    """The car's technician, and the manager for cars sent out to wait, get a phone notification."""
    from workflow import push
    from workflow.people import manager_of

    for mv in moves:
        ro = db.query(RepairOrder).filter(RepairOrder.id == mv.ro_id).first()
        title = (f"Move {ro.customer_name}'s car out of {mv.from_bay}" if mv.to_bay is None
                 else f"Bring {ro.customer_name}'s car into {mv.to_bay}" if mv.from_bay is None
                 else f"Move {ro.customer_name}'s car to {mv.to_bay}")
        u = db.query(User).filter(User.role == "technician", User.tech_id == mv.tech_id).first() if mv.tech_id else None
        if u:
            push.notify(u.id, title, mv.reason, url=f"/#/tech/{u.id}", tag=f"car-{mv.ro_id}", db=db)
        m = manager_of(mv.store_id, db)
        if m and mv.to_bay is None:
            push.notify(m.id, title, mv.reason, url=f"/#/manager/{m.id}", tag=f"car-{mv.ro_id}", db=db)


def tick(db: Session) -> List[str]:
    """The background check: time passes, jobs start, a bay hold runs out. Returns what moved."""
    from replan.service import latest_schedule
    from models import Store

    done: List[str] = []
    for store in db.query(Store).all():
        latest = latest_schedule(store.id, db)
        if latest is None:
            continue
        for mv in update(store.id, latest.schedule, db):
            done.append(f"car {mv.ro_id} {mv.from_bay or 'waiting area'} -> {mv.to_bay or 'waiting area'}")
    db.commit()
    return done


def live(store_id: int, schedule: Dict[str, Any], db: Session) -> Dict[str, Dict[str, Any]]:
    """Where every car is right now, for the screens (nothing saved, nobody told)."""
    return compute(store_id, schedule, db)


# ---------------------------------------------------------------- the technician's list

def move_out(mv: CarMove, db: Session) -> Dict[str, Any]:
    ro = db.query(RepairOrder).filter(RepairOrder.id == mv.ro_id).first()
    return {"id": mv.id, "ro_id": mv.ro_id, "customer": ro.customer_name if ro else "", "from_bay": mv.from_bay,
            "to_bay": mv.to_bay, "reason": mv.reason, "at": mv.created_at.isoformat(),
            "done_at": mv.done_at.isoformat() if mv.done_at else None}


def _current(rows: List[CarMove], db: Session) -> List[CarMove]:
    """The moves still worth doing: the newest for each car (even if a newer one went to another technician),
    and none for a car whose work is finished (it's ready for pickup: nothing to move)."""
    ros = {mv.ro_id for mv in rows}
    if not ros:
        return []
    newest = {ro: mid for ro, mid in db.query(CarMove.ro_id, func.max(CarMove.id)).filter(CarMove.ro_id.in_(ros))
              .group_by(CarMove.ro_id).all()}
    finished = {r.id for r in db.query(RepairOrder).filter(RepairOrder.id.in_(ros), RepairOrder.status == "completed").all()}
    return [mv for mv in rows if mv.id == newest.get(mv.ro_id) and mv.ro_id not in finished]


def for_tech(tech_id: int, db: Session) -> List[Dict[str, Any]]:
    """Moves still to do for this technician's cars, oldest first; a newer move of the same car replaces an older one,
    and a car whose job is finished has nothing left to move."""
    rows = (db.query(CarMove).filter(CarMove.tech_id == tech_id, CarMove.done_at.is_(None))
            .order_by(CarMove.id).all())
    return [move_out(mv, db) for mv in _current(rows, db)]


def mark_done(tech_id: int, ids: Optional[List[int]], db: Session) -> int:
    """The technician moved the car: that move and any older one for the same car are done."""
    q = db.query(CarMove).filter(CarMove.tech_id == tech_id, CarMove.done_at.is_(None))
    rows = q.all()
    if ids is not None:
        ros = {mv.ro_id for mv in rows if mv.id in set(ids)}
        rows = [mv for mv in rows if mv.ro_id in ros and mv.id <= max(i for i in ids)]
    for mv in rows:
        mv.done_at = clock.now()
    db.commit()
    return len(rows)


def for_store(store_id: int, db: Session) -> List[Dict[str, Any]]:
    """Moves nobody has marked done yet, for the manager."""
    rows = _current(db.query(CarMove).filter(CarMove.store_id == store_id, CarMove.done_at.is_(None)).order_by(CarMove.id).all(), db)
    names = {t.id: t.name for t in db.query(Technician).filter(Technician.store_id == store_id).all()}
    return [{**move_out(mv, db), "tech": names.get(mv.tech_id)} for mv in rows]


# ---------------------------------------------------------------- a part arrives: who carries on

def techs_before(ro_id: int, db: Session) -> Dict[str, Any]:
    """Who had this car's unfinished jobs before the part came, to see afterwards if someone else got them."""
    from replan.service import latest_schedule

    ro = db.query(RepairOrder).filter(RepairOrder.id == ro_id).first()
    latest = latest_schedule(ro.store_id, db) if ro else None
    jobs = {j["job_id"]: j.get("tech_id") for j in (latest.schedule.get("jobs", []) if latest else [])
            if j["ro_id"] == ro_id and not j.get("done_at")}
    return {"jobs": jobs, "tech_id": ro.tech_id if ro else None}


def summary(ro: RepairOrder, db: Session) -> str:
    """The car's story so far, for a technician who hasn't seen it: what's wrong, what's done, what's left."""
    from workflow.views import done_pieces, vehicle_label

    notes = []
    for s in db.query(Stall).filter(Stall.ro_id == ro.id).order_by(Stall.id).all():
        for n in s.notes or [{"text": s.note}]:
            if n.get("text") and n["text"] not in notes:
                notes.append(n["text"])
    from replan.service import latest_schedule

    latest = latest_schedule(ro.store_id, db)
    jobs = [j for j in (latest.schedule.get("jobs", []) if latest else []) if j["ro_id"] == ro.id]
    done = done_pieces(ro.id, db)
    did = [j["label"].lower() for j in jobs if j.get("idx", 0) in done]
    left = [j["label"].lower() for j in jobs if j.get("idx", 0) not in done]
    parts = []
    try:
        from workflow.views import part_states

        parts = [f"{p.get('name') or p['part_no']} ({p['state'].replace('_', ' ')})" for p in part_states(ro, db)["parts"]]
    except Exception:  # noqa: BLE001 - the summary is still useful without the parts list
        parts = []
    bits = [f"RO #{ro.id}, {ro.customer_name}'s {vehicle_label(ro, db)}. Booked for: {ro.job_type}."]
    if notes:
        bits.append("Found: " + " / ".join(f"\"{n}\"" for n in notes[-3:]) + ".")
    if parts:
        bits.append("Parts: " + ", ".join(parts) + ".")
    if did:
        bits.append("Done: " + ", ".join(did) + ".")
    if left:
        bits.append("Still to do: " + ", ".join(left) + ".")
    bits.append(f"Promised for {_t(ro.promised_at)}.")
    return " ".join(bits)


def after_part(ro: RepairOrder, what: str, before: Dict[str, Any], schedule: Dict[str, Any], db: Session,
               bay: Optional[str] = None) -> Optional[str]:
    """
    The part is here and the day was re-planned to start the job as soon as anyone can. The technician who
    had the car carries on if they're the one free soonest: they're told which bay. Otherwise the job goes to
    the technician who is free, as a hand-over with the car's story so far.
    """
    from models import JobHandover
    from workflow import push
    from workflow.handover import _tech_user
    from workflow.notices import drop_for

    mine = sorted((j for j in schedule.get("jobs", []) if j["ro_id"] == ro.id and not j.get("done_at")),
                  key=lambda j: j["start"])
    nxt = next((j for j in mine if j["state"] != "fixed"), mine[0] if mine else None)
    if nxt is None or not nxt.get("tech_id"):
        return None
    was = before["jobs"].get(nxt["job_id"]) or before.get("tech_id")
    now_tech = nxt["tech_id"]
    names = {t.id: t.name for t in db.query(Technician).filter(Technician.store_id == ro.store_id).all()}
    start = _t(_dt(nxt["start"]))
    place = bay or nxt["bay"]  # the bay the part was delivered to: the same one in every message
    is_ = "are" if what.endswith("s") or " and " in what else "is"
    if was is None or was == now_tech:
        line = (f"The {what} {is_} here: {names.get(now_tech, 'the technician')} carries on with "
                f"{ro.customer_name}'s {nxt['label'].lower()} in {place} at {start}.")
        audit(db, AGENT, "part_here_carry_on", {"ro_id": ro.id, "store_id": ro.store_id, "tech_id": now_tech}, line)
        u = _tech_user(now_tech, db)
        if u:
            push.notify(u.id, f"{what[:1].upper()}{what[1:]} {is_} here", f"{ro.customer_name}'s car goes to {place}: start at {start}.",
                        url=f"/#/tech/{u.id}", tag=f"part-{ro.id}", db=db)
        return line
    story = summary(ro, db)
    db.add(JobHandover(ro_id=ro.id, store_id=ro.store_id, from_tech_id=was, to_tech_id=now_tech, reason="part_arrived",
                       note=story[:1000], scope="one", created_at=clock.now()))
    line = (f"The {what} {is_} here and {names.get(was, 'the technician')} is busy, so {names.get(now_tech, 'another technician')} "
            f"starts {ro.customer_name}'s {nxt['label'].lower()} in {place} at {start}, with the car's story so far.")
    audit(db, AGENT, "job_dropped", {"ro_id": ro.id, "store_id": ro.store_id, "from_tech": was, "to_tech": now_tech,
                                     "reason": "part_arrived", "note": "", "scope": "one"}, line)
    drop_for([ro.id], db)  # the hand-over tells the new technician; no second notice
    u = _tech_user(now_tech, db)
    if u:
        push.notify(u.id, f"New job: {ro.customer_name}'s {nxt['label'].lower()}",
                    f"The {what} {is_} here and {names.get(was, 'the technician')} is busy. {place} at {start}. {story}"[:400],
                    url=f"/#/tech/{u.id}", tag=f"handover-{ro.id}", db=db)
    old = _tech_user(was, db)
    if old:
        push.notify(old.id, f"{ro.customer_name}'s {nxt['label'].lower()} went to {names.get(now_tech, 'another technician')}",
                    f"The {what} came while you were busy, so they start it now.", url=f"/#/tech/{old.id}",
                    tag=f"handover-{ro.id}", db=db)
    return line
