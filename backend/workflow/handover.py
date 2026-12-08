"""
Handing a job over. A technician who can't carry on (pulled onto other work, missing a skill or
tool, unwell, end of shift) drops one job or all of them, with a reason:

  1. Each dropped job is taken off them for the rest of the day: the planner never gives it back
     (`dropped_by`), and a job they had under way is no longer pinned to them. The car keeps its bay.
  2. Dropping all jobs, or choosing "go inactive", takes the technician out of the plan until they
     switch back to active.
  3. The store's day is re-planned, which picks the best free technician with the skill for each
     job. A job that is waiting for a part (so the planner doesn't place it) goes to the skilled
     technician with the fewest jobs. If nobody has the skill, the job is left unassigned and the
     manager is told.
  4. A JobHandover row records who, why and who took it. The new technician sees it on the job,
     with the full history (notes, parts, texts to the customer, chat, every logged step); the
     manager sees every handover and its reason in their inbox and reports.

Nothing here texts the customer: who works on the car is the shop's business. If the new plan
moves the pickup time, the usual rules for telling the customer apply.
"""
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, Optional, Set

from fastapi import HTTPException
from sqlalchemy.orm import Session

import clock
from models import ChatMessage, JobHandover, Message, RepairOrder, Stall, Technician, User
from trust.audit import audit

# What the technician picks, in the words the manager's report uses
REASONS: Dict[str, str] = {
    "other_job": "Pulled onto other urgent work",
    "skill": "Needs a skill or tool I don't have",
    "unwell": "Unwell or must leave",
    "shift_end": "End of shift or a long break",
    "other": "Other",
    "part_arrived": "The part came while they were busy",  # given by the agent, not picked by a technician
}


def _today_start() -> datetime:
    return datetime.combine(clock.now().date(), datetime.min.time())


def dropped_by(ro_id: int, db: Session) -> Set[int]:
    """Technicians who handed this repair order over today: it never goes back to them today."""
    rows = (db.query(JobHandover.from_tech_id)
            .filter(JobHandover.ro_id == ro_id, JobHandover.created_at >= _today_start()).all())
    return {r[0] for r in rows}


def _open_jobs(tech_id: int, db: Session) -> List[RepairOrder]:
    """Their cars today as the live plan has them (the same list as their app)."""
    from workflow.views import plan_jobs

    return [ro for ro, _ in plan_jobs(tech_id, db)]


def _fallback(ro: RepairOrder, db: Session) -> Optional[Technician]:
    """For a job the planner didn't place (waiting for a part): the skilled active technician with the fewest jobs."""
    excluded = dropped_by(ro.id, db)
    techs = (db.query(Technician)
             .filter(Technician.store_id == ro.store_id, Technician.available.isnot(False)).all())
    skilled = [t for t in techs if t.id not in excluded and ro.job_type in (t.skills or [])]
    if not skilled:
        return None
    load = {t.id: len(_open_jobs(t.id, db)) for t in skilled}
    return min(skilled, key=lambda t: (load[t.id], t.id))


def _tech_user(tech_id: Optional[int], db: Session) -> Optional[User]:
    return db.query(User).filter(User.role == "technician", User.tech_id == tech_id).first() if tech_id else None


def drop(tech: Technician, ro_ids: Optional[Iterable[int]], reason: str, note: str, go_inactive: bool,
         db: Session) -> Dict[str, Any]:
    """Hand over the given jobs (None = all of today's) and re-plan. Returns who took each one."""
    from replan.service import replan

    if reason not in REASONS:
        raise HTTPException(status_code=422, detail="Pick a reason")
    note = (note or "").strip()[:500]
    if reason == "other" and not note:
        raise HTTPException(status_code=422, detail="Say why in a few words")
    mine = _open_jobs(tech.id, db)
    every = ro_ids is None
    if every:
        jobs = mine
        go_inactive = True  # handing everything over means not taking new work either
    else:
        wanted = set(ro_ids)
        jobs = [r for r in mine if r.id in wanted]
        if len(jobs) != len(wanted):
            raise HTTPException(status_code=404, detail="That job isn't yours today")
    if not jobs and not go_inactive:
        raise HTTPException(status_code=409, detail="You have no jobs to hand over")

    now = clock.now()
    label = REASONS[reason] + (f": {note}" if note else "")
    rows: List[JobHandover] = []
    for ro in jobs:
        row = JobHandover(ro_id=ro.id, store_id=ro.store_id, from_tech_id=tech.id, reason=reason, note=note,
                          scope="all" if every else "one", created_at=now)
        db.add(row)
        rows.append(row)
    if go_inactive:
        tech.available = False
        tech.away_reason = label
        tech.away_since = now
    db.flush()

    if jobs or go_inactive:
        what = "all their jobs" if every else ", ".join(f"RO #{r.id}" for r in jobs) or "no jobs"
        replan(tech.store_id, "job_handover", db, commit=False,
               note=f"{tech.name} handed over {what} ({label}).")

    out = []
    for ro, row in zip(jobs, rows):
        db.refresh(ro)
        if ro.tech_id in (None, tech.id) or ro.tech_id in dropped_by(ro.id, db):
            other = _fallback(ro, db)
            ro.tech_id = other.id if other else None
        row.to_tech_id = ro.tech_id
        taker = db.query(Technician).filter(Technician.id == ro.tech_id).first() if ro.tech_id else None
        audit(db, tech.name, "job_dropped",
              {"ro_id": ro.id, "store_id": ro.store_id, "from_tech": tech.id, "to_tech": ro.tech_id,
               "reason": reason, "note": note, "scope": row.scope},
              f"{tech.name} handed RO #{ro.id} ({ro.customer_name}'s {ro.job_type}) "
              f"{'to ' + taker.name if taker else 'over, and nobody free has the skill'}. Reason: {label}.")
        out.append({"ro_id": ro.id, "customer": ro.customer_name, "job_type": ro.job_type,
                    "to": taker.name if taker else None})
    if go_inactive:
        audit(db, tech.name, "tech_inactive", {"tech_id": tech.id, "store_id": tech.store_id, "reason": reason},
              f"{tech.name} went inactive: {label}.")
    from workflow.notices import drop_for

    drop_for([ro.id for ro in jobs], db)  # the hand-over banner tells the new technician; no second notice
    db.commit()
    _tell(tech, out, label, db)
    return {"handed_over": out, "available": bool(tech.available), "reason": label}


def set_active(tech: Technician, db: Session) -> Dict[str, Any]:
    """Back at work: new jobs can come to them again (jobs they handed over today stay with the new technician)."""
    from replan.service import replan

    if tech.available is not False:
        return {"available": True}
    tech.available, tech.away_reason, tech.away_since = True, None, None
    audit(db, tech.name, "tech_active", {"tech_id": tech.id, "store_id": tech.store_id}, f"{tech.name} is back and taking jobs.")
    db.flush()
    replan(tech.store_id, "tech_back", db, commit=False, note=f"{tech.name} is back and can take jobs.")
    db.commit()
    return {"available": True}


def _tell(tech: Technician, out: List[Dict[str, Any]], label: str, db: Session) -> None:
    """A phone notification for each technician who got a job, and one for the store manager."""
    from workflow import push
    from workflow.people import manager_of

    by_taker: Dict[str, List[Dict[str, Any]]] = {}
    for o in out:
        by_taker.setdefault(o["to"] or "", []).append(o)
    for name, items in by_taker.items():
        if not name:
            continue
        taker = db.query(Technician).filter(Technician.store_id == tech.store_id, Technician.name == name).first()
        u = _tech_user(taker.id if taker else None, db)
        if u:
            first = items[0]
            push.notify(u.id, f"New job from {tech.name}",
                        f"RO #{first['ro_id']} · {first['customer']}'s {first['job_type']}"
                        + (f" and {len(items) - 1} more" if len(items) > 1 else "") + ". Tap to see what happened so far.",
                        url=f"/#/tech/{u.id}", tag=f"handover-{first['ro_id']}", db=db)
    m = manager_of(tech.store_id, db)
    if m and out:
        nobody = [o for o in out if not o["to"]]
        push.notify(m.id, f"{tech.name} handed over {len(out)} job{'s' if len(out) != 1 else ''}",
                    (f"{len(nobody)} need a technician. " if nobody else "") + f"Reason: {label}.",
                    url=f"/#/manager/{m.id}", tag=f"handover-tech-{tech.id}", db=db)


# ---------------------------------------------------------------- what the new technician and manager see

def handover_out(h: JobHandover, db: Session) -> Dict[str, Any]:
    names = {t.id: t.name for t in db.query(Technician).filter(Technician.id.in_([h.from_tech_id, h.to_tech_id or 0])).all()}
    ro = db.query(RepairOrder).filter(RepairOrder.id == h.ro_id).first()
    return {
        "id": h.id, "ro_id": h.ro_id, "customer": ro.customer_name if ro else "", "job_type": ro.job_type if ro else "",
        "from": names.get(h.from_tech_id, ""), "from_tech_id": h.from_tech_id,
        "to": names.get(h.to_tech_id) if h.to_tech_id else None, "to_tech_id": h.to_tech_id,
        "reason": h.reason, "reason_label": REASONS.get(h.reason, h.reason), "note": h.note, "scope": h.scope,
        "at": h.created_at.isoformat(), "seen": h.seen_at is not None,
    }


def latest_for(ro_id: int, tech_id: int, db: Session) -> Optional[Dict[str, Any]]:
    """The hand-over that brought this job to this technician today, if any."""
    h = (db.query(JobHandover)
         .filter(JobHandover.ro_id == ro_id, JobHandover.to_tech_id == tech_id, JobHandover.created_at >= _today_start())
         .order_by(JobHandover.id.desc()).first())
    return handover_out(h, db) if h else None


def history(ro: RepairOrder, db: Session) -> List[Dict[str, Any]]:
    """Everything that happened on this job, newest first: hand-overs, notes, parts, texts, chat and logged steps."""
    from trust.audit import recent

    items: List[Dict[str, Any]] = []
    for h in db.query(JobHandover).filter(JobHandover.ro_id == ro.id).all():
        o = handover_out(h, db)
        items.append({"at": o["at"], "kind": "handover", "who": o["from"],
                      "text": f"Handed over to {o['to'] or 'nobody yet'}. Reason: {o['reason_label']}" + (f" ({o['note']})" if o["note"] else "")})
    for s in db.query(Stall).filter(Stall.ro_id == ro.id).order_by(Stall.id).all():
        for i, n in enumerate(s.notes or [{"text": s.note}]):
            if n.get("text"):
                # Notes keep the shop time they were written at as text; order them by their stall
                items.append({"at": (s.created_at + timedelta(seconds=i)).isoformat(), "kind": "note",
                              "who": "Technician", "text": n["text"], "time_text": n.get("flagged_at")})
    for m in db.query(Message).filter(Message.ro_id == ro.id).all():
        items.append({"at": m.sent_at.isoformat(), "kind": "text", "who": "Text to the customer", "text": m.text})
    for c in db.query(ChatMessage).filter(ChatMessage.ro_id == ro.id).all():
        who = {"customer": ro.customer_name, "bot": "Assistant", "manager": c.author or "Manager"}.get(c.sender, c.author or c.sender)
        items.append({"at": c.created_at.isoformat(), "kind": "chat", "who": who, "text": c.text})
    for a in recent(db, ro_id=ro.id, limit=200):
        if a["action"] in ("job_dropped",):
            continue  # already listed as a hand-over
        items.append({"at": a["time"], "kind": "step", "who": a["actor"], "text": a.get("reason") or a["action"].replace("_", " ")})
    items.sort(key=lambda x: x["at"], reverse=True)
    return items


def report(store_id: int, db: Session, days: int = 30) -> Dict[str, Any]:
    """Hand-overs for the manager: each one with its reason, counted by reason and by technician."""
    since = _today_start() - timedelta(days=max(0, days - 1))
    rows = (db.query(JobHandover).filter(JobHandover.store_id == store_id, JobHandover.created_at >= since)
            .order_by(JobHandover.id.desc()).all())
    items = [handover_out(h, db) for h in rows]
    by_reason: Dict[str, int] = {}
    by_tech: Dict[str, int] = {}
    for o in items:
        by_reason[o["reason_label"]] = by_reason.get(o["reason_label"], 0) + 1
        by_tech[o["from"]] = by_tech.get(o["from"], 0) + 1
    away = [{"id": t.id, "name": t.name, "reason": t.away_reason, "since": t.away_since.isoformat() if t.away_since else None}
            for t in db.query(Technician).filter(Technician.store_id == store_id, Technician.available.is_(False)).all()]
    today = [o for o in items if o["at"] >= _today_start().isoformat()]
    return {
        "today": today,
        "items": items[:100],
        "by_reason": sorted(({"reason": k, "count": v} for k, v in by_reason.items()), key=lambda x: -x["count"]),
        "by_tech": sorted(({"tech": k, "count": v} for k, v in by_tech.items()), key=lambda x: -x["count"]),
        "unassigned": [o for o in today if not o["to"]],
        "away": away,
    }
