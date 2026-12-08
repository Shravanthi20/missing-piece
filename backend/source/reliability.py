"""
How far a supplier's promised delivery times can be trusted, learnt from its own deliveries.

Every delivery is recorded (models.Delivery): when the part was promised, when it came, and whether
it was damaged or the wrong part. From the last RELIABILITY_DAYS:

  on time      share of deliveries that came by the promised time
  buffer       a supplier on time less than RELIABILITY_ON_TIME_MIN of the time gets its average lateness
               (over all its deliveries, rounded up to the next quarter hour) added to the time it quotes
  problem rate share that came damaged or wrong; the ranking adds that share of a second wait for the
               part (problem rate x hours x idle-bay cost), the expected cost of having to find another

A supplier needs RELIABILITY_MIN_DELIVERIES before any of this applies: a short record isn't trusted
either way. Sister stores are recorded too (the parts counter sees them), but not marked down: their
courier is the group's own.
"""
import math
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

import clock
from config import settings
from models import Delivery


def record(db: Session, option: Dict[str, Any], ro_id: Optional[int], arrived_at: Optional[datetime],
           problem: Optional[str] = None) -> None:
    """A delivery for one chosen option: on time or late, usable or not."""
    promised = option.get("first_arrives_at") or option.get("arrives_at")
    db.add(Delivery(source=option.get("source", "").split(" (rush)")[0], source_type=option.get("source_type") or "supplier",
                    part_no=option.get("part_no"), ro_id=ro_id,
                    promised_at=datetime.fromisoformat(promised) if isinstance(promised, str) else promised,
                    arrived_at=arrived_at, problem=problem, created_at=clock.now()))
    db.flush()


def _quarter_up(hours: float) -> float:
    return math.ceil(round(hours * 4, 6)) / 4


def stats(source: str, db: Session, now: Optional[datetime] = None) -> Optional[Dict[str, Any]]:
    """This source's record, or None with no deliveries in the window."""
    now = now or clock.now()
    since = now - timedelta(days=settings.RELIABILITY_DAYS)
    rows: List[Delivery] = (db.query(Delivery).filter(Delivery.source == source, Delivery.created_at >= since)
                            .order_by(Delivery.id).all())
    if not rows:
        return None
    timed = [r for r in rows if r.promised_at and r.arrived_at]
    lateness = [max(0.0, (r.arrived_at - r.promised_at).total_seconds() / 3600) for r in timed]
    late = [h for h in lateness if h > 0.05]
    problems = [r for r in rows if r.problem]
    n = len(rows)
    on_time = (len(timed) - len(late)) / len(timed) if timed else 1.0
    enough = n >= settings.RELIABILITY_MIN_DELIVERIES
    buffer = _quarter_up(sum(lateness) / len(lateness)) if enough and timed and on_time < settings.RELIABILITY_ON_TIME_MIN else 0.0
    problem_rate = len(problems) / n if enough else 0.0
    return {
        "source": source,
        "deliveries": n,
        "late": len(late),
        "on_time_pct": round(on_time * 100),
        "avg_late_hours": round(sum(late) / len(late), 2) if late else 0.0,
        "problems": len(problems),
        "problem_rate": round(problem_rate, 3),
        "buffer_hours": buffer,
        "trusted": buffer == 0 and problem_rate == 0,
    }


def note(r: Optional[Dict[str, Any]]) -> str:
    """One line for the option card: why this supplier's time was changed or its total raised."""
    if not r or r["trusted"]:
        return ""
    bits = []
    if r["buffer_hours"]:
        bits.append(f"late {r['late']} of its last {r['deliveries']} deliveries, so "
                    f"{_hours(r['buffer_hours'])} is added to the time it quotes")
    if r["problem_rate"]:
        bits.append(f"{r['problems']} of {r['deliveries']} came damaged or wrong")
    text = "; ".join(bits)
    return text[:1].upper() + text[1:] + "."


def _hours(h: float) -> str:
    if h < 1:
        return f"{round(h * 60)} minutes"
    return f"{h:g} hour" + ("" if h == 1 else "s")


def board(db: Session) -> List[Dict[str, Any]]:
    """Every supplier's record, least trusted first (for the manager's Parts screen)."""
    from models import Supplier

    names = sorted({n for (n,) in db.query(Supplier.name).distinct().all()})
    out = []
    for name in names:
        r = stats(name, db) or {"source": name, "deliveries": 0, "late": 0, "on_time_pct": None, "avg_late_hours": 0.0,
                                "problems": 0, "problem_rate": 0.0, "buffer_hours": 0.0, "trusted": True}
        out.append({**r, "note": note(r) or ("Too few deliveries to judge yet." if r["deliveries"] < settings.RELIABILITY_MIN_DELIVERIES
                                             else "On time: its quoted times are used as they are.")})
    out.sort(key=lambda r: (r["trusted"], -(r["buffer_hours"] or 0), r["source"]))
    return out
