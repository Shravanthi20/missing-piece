"""
A plan reaches the people it changes. After every re-plan, each technician whose job moved
(another bay, a different start by 15 minutes or more, onto or off their list) gets a notice with
the old and new bay and time, and presses "Got it". The manager sees who hasn't seen theirs.

  * One open notice per job and technician. A later re-plan updates it (keeping what the
    technician last saw as "before"); a job that goes back to where it was before they saw it
    closes the notice, so a reshuffle that undoes itself never bothers anyone.
  * A job handed over by a technician isn't announced this way: the hand-over banner says it.
  * A new notice also goes to the technician's phone (if they turned notifications on).
"""
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy.orm import Session

import clock
from models import PlanNotice, RepairOrder, Technician, User

MIN_SHIFT = timedelta(minutes=15)

# The re-plan's reason, as the technician reads it
WHY = {
    "no_show": "a customer didn't turn up",
    "walk_in": "a walk-in was added",
    "part_late": "a part is running late",
    "part_arrived": "a part arrived",
    "part_wrong": "a part came wrong or damaged",
    "job_handover": "a job was handed over",
    "tech_back": "a technician is back",
    "customer_declined": "a customer said not now to a repair",
    "new work found": "new work was found",
    "customer approved": "a customer approved a repair",
    "customer_approved": "a customer approved a repair",
    "no source": "a part can't be found anywhere",
    "repair skipped": "a repair was left for another day",
    "part here": "a part arrived",
    "overtime approved": "overtime was approved",
    "booked for tomorrow": "a car was booked for tomorrow",
    "job_done": "a job finished",
}


def _ordered(reason: str, db: Session) -> Optional[str]:
    """'brake pads coming from Store B - Sister Store, arriving 11:15 AM' for an approved plan."""
    from models import Plan

    try:
        plan = db.query(Plan).filter(Plan.id == int(reason.rsplit("#", 1)[1])).first()
    except (IndexError, ValueError):
        return None
    opts = (plan.chosen_option or {}).get("options") if plan else None
    if not opts:
        return None
    names = sorted({(o.get("part_name") or o.get("part_no") or "part").split(" (")[0].lower() for o in opts})
    when = max((o.get("arrives_at") or "" for o in opts), default="")
    line = f"{' and '.join(names)} coming from {opts[0].get('source') or 'another store'}"
    return line + (f", arriving {_when(datetime.fromisoformat(str(when)))}" if when else "")


def _why(reason: str, note: Optional[str], focus: Optional[RepairOrder], ro_id: int, db: Optional[Session] = None) -> str:
    """Why this job moved, in a line: the change itself, and whose car it was if not this one."""
    if reason.startswith("approved plan"):
        what = _ordered(reason, db) if db is not None else None
        base = what or "a part was ordered"
    elif reason.startswith("after "):
        base = WHY.get(reason[6:], reason[6:].replace("_", " "))
    else:
        base = WHY.get(reason, reason.replace("_", " "))
    said = (note or "").split(". ")[0].rstrip(".") if note else ""
    if reason == "new work found" and focus is not None:
        said = f"New work found on {focus.customer_name}'s car"  # the planner's note says "waiting for her yes", which goes stale
    if focus is not None and focus.id != ro_id:
        return f"{said} (RO #{focus.id})." if said else f"Because of {focus.customer_name}'s car (RO #{focus.id}): {base}."
    return f"{said or base[0].upper() + base[1:]}."


def _dt(v: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(v) if v else None


def _same(a: Tuple[Optional[str], Optional[datetime]], b: Tuple[Optional[str], Optional[datetime]]) -> bool:
    """Same place for this technician: both off their list, or same bay and within 15 minutes."""
    if a[0] is None or b[0] is None:
        return a[0] is None and b[0] is None
    if a[0] != b[0]:
        return False
    if a[1] is None or b[1] is None:
        return True
    return abs(a[1] - b[1]) < MIN_SHIFT


def record(store_id: int, schedule: Dict[str, Any], reason: str, db: Session,
           note: Optional[str] = None, focus_ro: Optional[int] = None) -> List[PlanNotice]:
    """Open or update a notice for every technician a re-plan moved a job for."""
    now = clock.now()
    focus = db.query(RepairOrder).filter(RepairOrder.id == focus_ro).first() if focus_ro else None
    names = {t.id: t.name for t in db.query(Technician).filter(Technician.store_id == store_id).all()}
    open_rows = {(n.ro_id, n.job_idx, n.tech_id): n for n in
                 db.query(PlanNotice).filter(PlanNotice.store_id == store_id, PlanNotice.acked_at.is_(None)).all()}
    fresh: List[PlanNotice] = []
    for j in schedule.get("jobs", []):
        was = j.get("was") or {}
        if not was.get("start") and not was.get("tech_id"):
            continue  # first plan for this job: nothing moved
        old_tech, new_tech = was.get("tech_id"), j.get("tech_id")
        for tid in {old_tech, new_tech} - {None}:
            old = (was.get("bay"), _dt(was.get("start"))) if old_tech == tid else (None, None)
            new = (j.get("bay"), _dt(j.get("start"))) if new_tech == tid else (None, None)
            key = (j["ro_id"], j.get("idx", 0), tid)
            row = open_rows.get(key)
            if row is not None:
                old = (row.old_bay, row.old_start)  # what they last saw
            else:
                seen = last_seen(key, db)
                if seen is not None:
                    old = (seen.new_bay, seen.new_start)  # the last change they confirmed, not the booking
            if _same(old, new):
                if row is not None:
                    db.delete(row)  # moved back before they saw it
                continue
            if row is not None and _same((row.new_bay, row.new_start), new):
                continue  # this re-plan didn't move it again: it keeps the reason it moved for
            if j.get("done_at"):
                continue  # their own finished work: nothing to tell them
            started = _dt(j.get("start"))
            if (j.get("state") == "fixed" and started is not None and started <= now and old_tech == new_tech == tid
                    and old[0] == new[0]):
                continue  # already working on it in the same bay: a different planned start is no news
            other = names.get(new_tech if tid == old_tech else old_tech) if old_tech != new_tech else None
            if row is None:
                row = PlanNotice(store_id=store_id, ro_id=j["ro_id"], job_idx=j.get("idx", 0), tech_id=tid,
                                 old_bay=old[0], old_start=old[1], created_at=now)
                db.add(row)
                fresh.append(row)
            why = _why(reason, note, focus, j["ro_id"], db)
            row.new_bay, row.new_start, row.other_tech, row.reason, row.updated_at = new[0], new[1], other, why, now
    db.flush()
    _tell(fresh, db)
    return fresh


def last_seen(key: Tuple[int, int, int], db: Session) -> Optional[PlanNotice]:
    """The last plan change this technician confirmed for this job (what they now expect)."""
    ro_id, idx, tid = key
    return (db.query(PlanNotice).filter(PlanNotice.ro_id == ro_id, PlanNotice.job_idx == idx, PlanNotice.tech_id == tid,
                                        PlanNotice.acked_at.isnot(None))
            .order_by(PlanNotice.acked_at.desc(), PlanNotice.id.desc()).first())


def drop_for(ro_ids: Iterable[int], db: Session) -> None:
    """A hand-over says it already: no separate "your plan changed" notice for these jobs."""
    ids = list(ro_ids)
    if ids:
        db.query(PlanNotice).filter(PlanNotice.ro_id.in_(ids), PlanNotice.acked_at.is_(None)).delete(synchronize_session=False)
        tags = {f"plan-{i}" for i in ids}
        if "push_out" in db.info:  # and no phone notification for them either
            db.info["push_out"] = [p for p in db.info["push_out"] if p["data"].get("tag") not in tags]


def _when(d: Optional[datetime]) -> str:
    return d.strftime("%I:%M %p").lstrip("0") if d else ""


def _live(n: PlanNotice, ro: Optional[RepairOrder], db: Session) -> Tuple[str, Optional[Dict[str, Any]]]:
    """The job the notice is about (the booked job, or the repair found during it) and where the live plan has it now."""
    from replan.service import latest_schedule

    latest = latest_schedule(n.store_id, db)
    piece = next((j for j in (latest.schedule.get("jobs", []) if latest else [])
                  if j["ro_id"] == n.ro_id and j.get("idx", 0) == n.job_idx), None)
    if n.job_idx:
        label = (piece or {}).get("label") or _found_label(n, db)
    else:
        label = ro.job_type if ro else "job"
    return label.lower(), piece


def _found_label(n: PlanNotice, db: Session) -> str:
    """The found repair's name (the part, "water pump") when the live plan no longer has the job: from an
    earlier plan, else from the parts found on the car. Never the generic "repair found during the job"."""
    from models import Schedule

    for row in (db.query(Schedule).filter(Schedule.store_id == n.store_id).order_by(Schedule.id.desc()).limit(40).all()):
        for j in (row.schedule or {}).get("jobs", []):
            if j["ro_id"] == n.ro_id and j.get("idx", 0) == n.job_idx and j.get("label"):
                return j["label"]
    from workflow.views import part_states

    ro = db.query(RepairOrder).filter(RepairOrder.id == n.ro_id).first()
    cats = [p.get("category") for p in (part_states(ro, db)["parts"] if ro else []) if p.get("category")]
    return cats[-1] if cats else "repair"


def out(n: PlanNotice, db: Session) -> Dict[str, Any]:
    ro = db.query(RepairOrder).filter(RepairOrder.id == n.ro_id).first()
    kind = "added" if n.old_bay is None else "removed" if n.new_bay is None else "moved"
    # A job they saw taken away comes back to them
    back = kind == "added" and db.query(PlanNotice).filter(
        PlanNotice.ro_id == n.ro_id, PlanNotice.job_idx == n.job_idx, PlanNotice.tech_id == n.tech_id,
        PlanNotice.id != n.id, PlanNotice.new_bay.is_(None), PlanNotice.acked_at.isnot(None)).first() is not None
    tech = db.query(Technician).filter(Technician.id == n.tech_id).first()
    label, piece = _live(n, ro, db)
    return {
        "id": n.id, "kind": kind, "back": back, "ro_id": n.ro_id, "job_idx": n.job_idx,
        "customer": ro.customer_name if ro else "", "job_type": ro.job_type if ro else "",
        "job": label,
        "now": {"tech": piece.get("tech"), "bay": piece.get("bay"), "start": piece.get("start"), "end": piece.get("end"),
                "done_at": piece.get("done_at")} if piece else None,
        "tech_id": n.tech_id, "tech": tech.name if tech else "",
        "old_bay": n.old_bay, "old_start": n.old_start.isoformat() if n.old_start else None,
        "new_bay": n.new_bay, "new_start": n.new_start.isoformat() if n.new_start else None,
        "other_tech": n.other_tech, "reason": n.reason,
        "at": n.updated_at.isoformat(), "seen_at": n.acked_at.isoformat() if n.acked_at else None,
    }


def _past(n: PlanNotice, now: datetime) -> bool:
    """A move whose old and new times have both gone by is no news any more; a job taken away stays until Got it."""
    if n.new_bay is None:
        return False
    return (n.new_start is not None and n.new_start < now) and (n.old_start is None or n.old_start < now)


def for_tech(tech_id: int, db: Session, seen: bool = False) -> List[Dict[str, Any]]:
    """Open notices; with seen, today's confirmed ones too (so the day still shows a job that went to someone else)."""
    now = clock.now()
    q = db.query(PlanNotice).filter(PlanNotice.tech_id == tech_id)
    if seen:
        start = datetime.combine(now.date(), datetime.min.time())
        q = q.filter((PlanNotice.acked_at.is_(None)) | (PlanNotice.updated_at >= start))
    else:
        q = q.filter(PlanNotice.acked_at.is_(None))
    return [out(n, db) for n in q.order_by(PlanNotice.updated_at).all() if n.acked_at is not None or not _past(n, now)]


def ack(tech_id: int, ids: Optional[List[int]], db: Session) -> int:
    q = db.query(PlanNotice).filter(PlanNotice.tech_id == tech_id, PlanNotice.acked_at.is_(None))
    if ids is not None:
        q = q.filter(PlanNotice.id.in_(ids))
    n = q.update({"acked_at": clock.now()}, synchronize_session=False)
    db.commit()
    return n


def for_manager(store_id: int, db: Session) -> Dict[str, Any]:
    """Who hasn't seen their plan change yet (oldest first), and how many have today."""
    start = datetime.combine(clock.now().date(), datetime.min.time())
    unseen = (db.query(PlanNotice).filter(PlanNotice.store_id == store_id, PlanNotice.acked_at.is_(None))
              .order_by(PlanNotice.created_at).all())
    seen = (db.query(PlanNotice).filter(PlanNotice.store_id == store_id, PlanNotice.acked_at >= start).count())
    return {"unseen": [out(n, db) for n in unseen], "seen_today": seen}


def _tell(fresh: List[PlanNotice], db: Session) -> None:
    from workflow import push

    for n in fresh:
        u = db.query(User).filter(User.role == "technician", User.tech_id == n.tech_id).first()
        if not u:
            continue
        o = out(n, db)
        what = f"The {o['job']} on {o['customer']}'s car (RO #{o['ro_id']})"
        if o["kind"] == "added" and o["back"]:
            body = f"Back to you: {o['tech']} is free now. {what}: {o['new_bay']} at {_when(n.new_start)}."
        elif o["kind"] == "added":
            body = f"{what} is yours: {o['new_bay']} at {_when(n.new_start)}."
        elif o["kind"] == "removed":
            body = f"{what} is off your list" + (f" · now with {o['other_tech']}." if o["other_tech"] else ".")
        else:
            body = f"{what} moved: {o['old_bay']} {_when(n.old_start)} → {o['new_bay']} {_when(n.new_start)}."
        body += f" {o['reason']}"
        push.notify(u.id, "Your plan changed", body, url=f"/#/tech/{u.id}", tag=f"plan-{n.ro_id}", db=db)
