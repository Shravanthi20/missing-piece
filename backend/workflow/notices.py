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
}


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


def record(store_id: int, schedule: Dict[str, Any], reason: str, db: Session) -> List[PlanNotice]:
    """Open or update a notice for every technician a re-plan moved a job for."""
    now = clock.now()
    why = WHY.get(reason, reason.replace("_", " "))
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
            if _same(old, new):
                if row is not None:
                    db.delete(row)  # moved back before they saw it
                continue
            other = names.get(new_tech if tid == old_tech else old_tech)
            if row is None:
                row = PlanNotice(store_id=store_id, ro_id=j["ro_id"], job_idx=j.get("idx", 0), tech_id=tid,
                                 old_bay=old[0], old_start=old[1], created_at=now)
                db.add(row)
                fresh.append(row)
            row.new_bay, row.new_start, row.other_tech, row.reason, row.updated_at = new[0], new[1], other, why, now
    db.flush()
    _tell(fresh, db)
    return fresh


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


def out(n: PlanNotice, db: Session) -> Dict[str, Any]:
    ro = db.query(RepairOrder).filter(RepairOrder.id == n.ro_id).first()
    kind = "added" if n.old_bay is None else "removed" if n.new_bay is None else "moved"
    tech = db.query(Technician).filter(Technician.id == n.tech_id).first()
    return {
        "id": n.id, "kind": kind, "ro_id": n.ro_id, "job_idx": n.job_idx,
        "customer": ro.customer_name if ro else "", "job_type": ro.job_type if ro else "",
        "tech_id": n.tech_id, "tech": tech.name if tech else "",
        "old_bay": n.old_bay, "old_start": n.old_start.isoformat() if n.old_start else None,
        "new_bay": n.new_bay, "new_start": n.new_start.isoformat() if n.new_start else None,
        "other_tech": n.other_tech, "reason": n.reason,
        "at": n.updated_at.isoformat(), "seen_at": n.acked_at.isoformat() if n.acked_at else None,
    }


def for_tech(tech_id: int, db: Session) -> List[Dict[str, Any]]:
    rows = (db.query(PlanNotice).filter(PlanNotice.tech_id == tech_id, PlanNotice.acked_at.is_(None))
            .order_by(PlanNotice.updated_at).all())
    return [out(n, db) for n in rows]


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
        what = f"RO #{o['ro_id']} · {o['customer']}'s {o['job_type']}"
        if o["kind"] == "added":
            body = f"New for you: {what}, {o['new_bay']} at {_when(n.new_start)}."
        elif o["kind"] == "removed":
            body = f"Off your list: {what}" + (f", now with {o['other_tech']}." if o["other_tech"] else ".")
        else:
            body = f"{what}: {o['old_bay']} {_when(n.old_start)} → {o['new_bay']} {_when(n.new_start)}."
        push.notify(u.id, "Your plan changed", body, url=f"/#/tech/{u.id}", tag=f"plan-{n.ro_id}", db=db)
