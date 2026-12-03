"""
replan(): rebuild a store's day so no bay or technician sits idle while a part is on its way.

It loads today's open repair orders, works out what each one needs (skills, labour time,
the earliest it can start), runs the CP-SAT scheduler, saves the result as the store's live
plan, and describes what changed in plain words.
"""
import math
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

import clock
from config import settings
from models import Bay, JobPart, Part, Plan, RepairOrder, Schedule, Stall, Technician, Vehicle
from replan.scheduler import Job, Tech, solve
from spot.parts_map import parts_for_job

OPEN_RO = ("scheduled", "in_progress", "stalled")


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


def _extra_work(ro: RepairOrder, stall: Optional[Stall], db: Session) -> Tuple[List[str], int, set]:
    """Repairs found during the job (beyond the booked job type): their categories, labour minutes, skills."""
    if stall is None:
        return [], 0, set()
    job_cats = {c.lower() for c in parts_for_job(ro.job_type, db=db)}
    extra: List[str] = []
    for pno in list(stall.missing or []) + list(stall.held or []):
        part = db.query(Part).filter(Part.part_no == pno).first()
        if part and part.category.lower() not in job_cats and part.category not in extra:
            extra.append(part.category)
    minutes = sum(settings.ADDED_LABOR_MINUTES.get(c, settings.DEFAULT_ADDED_LABOR_MINUTES) for c in extra)
    skills = {jt for jt in (_job_type_for(c, db) for c in extra) if jt}
    return extra, minutes, skills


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


def latest_schedule(store_id: int, db: Session) -> Optional[Schedule]:
    return db.query(Schedule).filter(Schedule.store_id == store_id).order_by(Schedule.id.desc()).first()


def _gather(store_id: int, now: datetime, db: Session) -> Dict[str, Any]:
    """Everything the scheduler needs, plus the facts the plan is explained with."""
    bays = db.query(Bay).filter(Bay.store_id == store_id).order_by(Bay.id).all()
    techs = db.query(Technician).filter(Technician.store_id == store_id).order_by(Technician.id).all()
    ros = (
        db.query(RepairOrder)
        .filter(RepairOrder.store_id == store_id, RepairOrder.scheduled_date == _now().date(), RepairOrder.status.in_(OPEN_RO))
        .order_by(RepairOrder.promised_at, RepairOrder.id)
        .all()
    )
    prev = latest_schedule(store_id, db)
    prev_jobs = {j["ro_id"]: j for j in (prev.schedule.get("jobs", []) if prev else [])}

    items = []
    for ro in ros:
        stall = (
            db.query(Stall)
            .filter(Stall.ro_id == ro.id, Stall.status.in_(("open", "sourced")))
            .order_by(Stall.id.desc())
            .first()
        )
        extra, extra_min, extra_skills = _extra_work(ro, stall, db)
        minutes = ro.duration_minutes + extra_min
        booked_start = ro.promised_at - timedelta(minutes=ro.duration_minutes)
        item = {
            "ro": ro,
            "stall": stall,
            "extra": extra,
            "minutes": minutes,
            "skills": {ro.job_type} | extra_skills,
            "label": _label(ro, extra),
            "booked": (ro.bay_id, ro.tech_id, booked_start, ro.promised_at),
            "prev": prev_jobs.get(ro.id),
            "state": "planned",
            "earliest": now,
            "fixed": None,
            "arrival": None,
            "waiting_reason": None,
        }
        if stall is not None and stall.status == "open":
            item["state"] = "waiting"
            item["waiting_reason"] = "Stuck: waiting for a fix to be approved"
        elif stall is not None and stall.status == "sourced":
            arrival, _plan = _arrival(ro, db)
            if arrival is None:
                item["state"] = "waiting"
                item["waiting_reason"] = "Part ordered: delivery time to confirm"
            else:
                item["state"] = "part_coming"
                item["arrival"] = arrival
                item["earliest"] = max(now, arrival)
        else:
            p = item["prev"]
            if p and p.get("start") and datetime.fromisoformat(p["start"]) < now:
                item["state"] = "fixed"  # already started under the previous plan
                item["fixed"] = (p["bay_id"], p["tech_id"], datetime.fromisoformat(p["start"]))
            elif ro.status == "in_progress" and ro.bay_id and ro.tech_id:
                item["state"] = "fixed"
                start = datetime.fromisoformat(p["start"]) if p and p.get("start") else booked_start
                item["fixed"] = (p["bay_id"] if p else ro.bay_id, p["tech_id"] if p else ro.tech_id, start)
        items.append(item)
    return {"bays": bays, "techs": techs, "items": items, "prev": prev}


def _job_out(item, placement, base, bays_by_id, techs_by_id) -> Dict[str, Any]:
    ro = item["ro"]
    start = base + timedelta(minutes=placement.start * _slot()) if placement else None
    end = base + timedelta(minutes=placement.end * _slot()) if placement else None
    pickup = end + timedelta(minutes=settings.PICKUP_BUFFER_MINUTES) if end else None
    late = max(0, int((end - ro.promised_at).total_seconds() // 60)) if end else 0
    p = item["prev"]
    was_bay, was_tech, was_start, was_end = (
        (p["bay_id"], p["tech_id"], datetime.fromisoformat(p["start"]), datetime.fromisoformat(p["end"]))
        if p and p.get("start")
        else item["booked"]
    )
    moved_bay = placement is not None and was_bay is not None and placement.bay != was_bay
    moved_time = placement is not None and was_start is not None and start != was_start
    return {
        "ro_id": ro.id,
        "customer": ro.customer_name,
        "vehicle": item.get("vehicle", ""),
        "job_type": ro.job_type,
        "label": item["label"],
        "extra": item["extra"],
        "state": item["state"],
        "bay_id": placement.bay if placement else None,
        "bay": bays_by_id.get(placement.bay, "") if placement else "",
        "tech_id": placement.tech if placement else None,
        "tech": techs_by_id.get(placement.tech, "") if placement else "",
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if end else None,
        "minutes": item["minutes"],
        "promised_at": ro.promised_at.isoformat(),
        "pickup_at": pickup.isoformat() if pickup else None,
        "late_minutes": late,
        "part_arrives_at": item["arrival"].isoformat() if item["arrival"] else None,
        "moved_bay": moved_bay,
        "moved_time": moved_time,
        "was": {
            "bay_id": was_bay,
            "bay": bays_by_id.get(was_bay, "") if was_bay else "",
            "tech": techs_by_id.get(was_tech, "") if was_tech else "",
            "start": was_start.isoformat() if was_start else None,
            "end": was_end.isoformat() if was_end else None,
        },
    }


def _changes(jobs: List[Dict[str, Any]], waiting, unscheduled, crew: Dict[int, Tuple[int, int]]) -> List[str]:
    """What changed, in plain words, most important first. Short, and no sentence repeated."""
    out: List[str] = []
    crew_pairs = set(crew.values())
    dt = datetime.fromisoformat
    for j in jobs:
        if j["state"] == "part_coming":
            parts = " and ".join(j["extra"]) or "part"
            ready, promised = dt(j["pickup_at"]), dt(j["promised_at"])
            out.append(
                f"{possessive(j['customer'], True)} {j['label'].lower()} restarts at {fmt(dt(j['start']))} in {j['bay']}, after the "
                f"{parts} arrives at {fmt(dt(j['part_arrives_at']))}. Ready {fmt(ready)}"
                + (f" (promised {fmt(promised)})." if ready > promised else ", on time.")
            )
    said_crew = set()
    for j in jobs:
        pair = (j["bay_id"], j["tech_id"])
        if j["state"] == "planned" and pair in crew_pairs and j["moved_bay"]:
            span = fmt_range(dt(j["start"]), dt(j["end"]))
            if pair in said_crew:
                out.append(f"{possessive(j['customer'], True)} {j['label'].lower()} also moves into {j['bay']}, {span}.")
            else:
                out.append(f"{possessive(j['customer'], True)} {j['label'].lower()} moves into {j['bay']} with {j['tech']}, {span}, so {j['tech']} keeps working.")
                said_crew.add(pair)
    for j in jobs:
        crew_move = (j["bay_id"], j["tech_id"]) in crew_pairs and j["moved_bay"]
        # Only what someone would notice: a new bay, or a job now finishing later than before.
        # Jobs pulled earlier are the plan working as intended and stay off this list.
        pushed_later = j["moved_time"] and j["was"]["end"] and dt(j["end"]) > dt(j["was"]["end"])
        if j["state"] == "planned" and not crew_move and (j["moved_bay"] or pushed_later):
            was = f" (was {j['was']['bay']})" if j["moved_bay"] and j["was"]["bay"] else ""
            out.append(f"{possessive(j['customer'], True)} {j['label'].lower()}: {fmt_range(dt(j['start']), dt(j['end']))}, {j['bay']}{was}, {j['tech']}.")
    for w in waiting:
        out.append(f"{possessive(w['customer'], True)} {w['label'].lower()} is not planned yet. {w['reason']}.")
    for u in unscheduled:
        out.append(f"{possessive(u['customer'], True)} {u['label'].lower()} doesn't fit today: {u['reason']}.")
    return out


def build(store_id: int, db: Session, reason: str, now: Optional[datetime] = None, solve_it: bool = True) -> Dict[str, Any]:
    """Compute a plan for the store. With solve_it=False it describes the plan as booked."""
    now = now or _now()
    data = _gather(store_id, now, db)
    bays, techs, items = data["bays"], data["techs"], data["items"]
    bays_by_id = {b.id: b.name for b in bays}
    techs_by_id = {t.id: t.name for t in techs}
    for it in items:
        it["vehicle"] = _vehicle_label(db, it["ro"].vin)

    windows = {t.id: shift_window(t, now) for t in techs}
    starts = [now] + [w[0] for w in windows.values()] + [it["fixed"][2] for it in items if it["fixed"]]
    starts += [it["booked"][2] for it in items if not solve_it]
    base = floor_slot(min(starts))
    ends = [w[1] for w in windows.values()] + [it["ro"].promised_at for it in items]
    horizon_dt = ceil_slot(max(ends + [now + timedelta(hours=1)]))
    to_slot = lambda dt: int((dt - base).total_seconds() // 60) // _slot()  # noqa: E731
    to_slot_up = lambda dt: math.ceil((dt - base).total_seconds() / 60 / _slot())  # noqa: E731
    horizon = to_slot_up(horizon_dt)

    crew: Dict[int, Tuple[int, int]] = {}
    for it in items:
        if it["state"] == "part_coming" and it["booked"][0] and it["booked"][1]:
            crew[it["ro"].id] = (it["booked"][0], it["booked"][1])

    plannable = [it for it in items if it["state"] != "waiting"]
    placements, unscheduled_reasons, status, ms = {}, {}, "BOOKED", 0
    if solve_it:
        jobs = []
        for it in plannable:
            ro = it["ro"]
            dur = math.ceil(it["minutes"] / _slot())
            fixed = None
            if it["fixed"]:
                fb, ft, fs = it["fixed"]
                fixed = (fb, ft, to_slot(fs))
            jobs.append(
                Job(
                    key=ro.id,
                    duration=dur,
                    earliest=to_slot_up(it["earliest"]),
                    skills=it["skills"],
                    promised=to_slot(ro.promised_at),
                    booked_bay=it["booked"][0],
                    booked_tech=it["booked"][1],
                    fixed=fixed,
                )
            )
        # Each technician's home bay: where their job under way is, else where most of their bookings are.
        home: Dict[int, int] = {}
        for it in items:
            if it["fixed"]:
                home[it["fixed"][1]] = it["fixed"][0]
        for t in techs:
            if t.id not in home:
                bays_booked = [it["booked"][0] for it in items if it["booked"][1] == t.id and it["booked"][0]]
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
    else:
        from replan.scheduler import Placement

        for it in plannable:
            bay, tech, bstart, bend = it["booked"]
            if bay and tech:
                placements[it["ro"].id] = Placement(bay, tech, to_slot(bstart), to_slot_up(bend))

    jobs_out, unscheduled = [], []
    for it in plannable:
        ro = it["ro"]
        if ro.id in placements:
            jobs_out.append(_job_out(it, placements[ro.id], base, bays_by_id, techs_by_id))
        else:
            unscheduled.append(
                {"ro_id": ro.id, "customer": ro.customer_name, "label": it["label"], "reason": unscheduled_reasons.get(ro.id, "no bay or technician booked")}
            )
    waiting = [
        {
            "ro_id": it["ro"].id,
            "customer": it["ro"].customer_name,
            "vehicle": it["vehicle"],
            "label": it["label"],
            "bay": bays_by_id.get(it["booked"][0], ""),
            "promised_at": it["ro"].promised_at.isoformat(),
            "reason": it["waiting_reason"],
        }
        for it in items
        if it["state"] == "waiting"
    ]
    jobs_out.sort(key=lambda j: (j["bay_id"] or 0, j["start"] or ""))
    # What to show: from the hour before the first job (or now) to the hour after the last pickup.
    starts = [now] + [datetime.fromisoformat(j["start"]) for j in jobs_out if j["state"] == "fixed"]
    view_start = floor_slot(min(starts))
    ends = [now] + [datetime.fromisoformat(j["pickup_at"]) for j in jobs_out]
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
        "pickups": {str(j["ro_id"]): j["pickup_at"] for j in jobs_out},
        "changes": _changes(jobs_out, waiting, unscheduled, crew) if solve_it else [],
        "solver": {"status": status, "ms": ms},
    }


def replan(
    store_id: int,
    reason: str,
    db: Session,
    plan: Optional[Plan] = None,
    commit: bool = True,
    now: Optional[datetime] = None,
    note: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Re-plan the store's day and make it live: save it, move each job to its new bay and
    technician, and (after an approval) keep it on the approved plan too.
    """
    db.flush()  # the caller's pending changes (an approval, a no-show, a walk-in) must be visible to the plan
    schedule = build(store_id, db, reason, now=now)
    if note:
        schedule["changes"] = [note] + schedule["changes"]
    for j in schedule["jobs"]:
        if j["state"] in ("planned",) and j["bay_id"]:
            ro = db.query(RepairOrder).filter(RepairOrder.id == j["ro_id"]).first()
            ro.bay_id, ro.tech_id = j["bay_id"], j["tech_id"]
    db.add(Schedule(store_id=store_id, reason=reason, schedule=schedule))
    if plan is not None:
        plan.schedule = schedule
    if commit:
        db.commit()
    else:
        db.flush()
    return schedule


def current(store_id: int, db: Session) -> Dict[str, Any]:
    """The live plan: the latest re-plan, or the day as booked if nothing has been re-planned."""
    latest = latest_schedule(store_id, db)
    if latest is None:
        return build(store_id, db, "booked", solve_it=False)
    schedule = dict(latest.schedule)
    # A job that got stuck after this plan was made is flagged, so the plan doesn't look wrong.
    stuck_now = {s.ro_id for s in db.query(Stall).filter(Stall.status == "open").all()}
    schedule["jobs"] = [{**j, "stuck_since_plan": j["ro_id"] in stuck_now} for j in schedule["jobs"]]
    return schedule
