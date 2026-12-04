"""
Sources that sent a wrong or damaged part for a repair order. They are left out when the agent
(or a manager) looks for that part again for the same car.
"""
import json
from typing import Any, Dict, List, Optional

from models import AppState


def _key(ro_id: int) -> str:
    return f"bad_sources:{ro_id}"


def bad_sources(ro_id: int, db) -> List[Dict[str, Any]]:
    row = db.query(AppState).filter(AppState.key == _key(ro_id)).first()
    return json.loads(row.value) if row else []


def add_bad_source(ro_id: int, option: Dict[str, Any], db, problem: str = "wrong",
                   by: Optional[str] = None, at: Optional[str] = None) -> None:
    items = bad_sources(ro_id, db)
    items.append({"part_no": option["part_no"], "source_type": option["source_type"], "source_id": option.get("source_id"),
                  "problem": problem, "by": by, "at": at})
    row = db.query(AppState).filter(AppState.key == _key(ro_id)).first()
    if row:
        row.value = json.dumps(items)
    else:
        db.add(AppState(key=_key(ro_id), value=json.dumps(items)))
    db.flush()


def is_bad(option: Dict[str, Any], bad: List[Dict[str, Any]]) -> bool:
    return any(b["part_no"] == option["part_no"] and b["source_type"] == option["source_type"]
               and b.get("source_id") == option.get("source_id") for b in bad)


def last_problem(ro_id: int, part_nos: List[str], db) -> Optional[Dict[str, Any]]:
    """The latest wrong or damaged delivery of a part this job is still looking for, if any."""
    for b in reversed(bad_sources(ro_id, db)):
        if b["part_no"] in part_nos or not part_nos:
            return b
    return None
