"""
audit(): one line in the decision log for every step the agent or a person takes.

Each row records who acted (the agent or the manager), what they did, what they saw (input)
and why (reason). Rows are written in the caller's transaction, so a rolled-back approval
leaves no half-written trail; failures are logged with audit_now(), which commits on its own.
"""
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

import clock
from database import SessionLocal
from models import AuditLog

AGENT = "Missing Piece"
MANAGER = "Service manager"


def audit(db: Session, actor: str, action: str, input: Optional[Dict[str, Any]] = None, reason: str = "") -> AuditLog:
    row = AuditLog(time=clock.now(), actor=actor, action=action, input=input or {}, reason=reason)
    db.add(row)
    db.flush()
    return row


def audit_now(actor: str, action: str, input: Optional[Dict[str, Any]] = None, reason: str = "") -> None:
    """Log in a separate, committed transaction (survives the caller's rollback)."""
    with SessionLocal() as db:
        audit(db, actor, action, input, reason)
        db.commit()


def recent(db: Session, ro_id: Optional[int] = None, limit: int = 200) -> List[Dict[str, Any]]:
    rows = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(2000).all()
    out = []
    for r in rows:
        data = r.input or {}
        if ro_id is not None and data.get("ro_id") != ro_id:
            continue
        out.append(
            {
                "id": r.id,
                "time": r.time.isoformat(),
                "actor": r.actor,
                "action": r.action,
                "ro_id": data.get("ro_id"),
                "store_id": data.get("store_id"),
                "input": data,
                "reason": r.reason or "",
            }
        )
        if len(out) >= limit:
            break
    return out
