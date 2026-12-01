from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from database import SessionLocal
from models import Part, Stock


def check_stock(
    store_id: int, part_nos: List[str], db: Optional[Session] = None
) -> Dict[str, Any]:
    """
    Split part_nos into 'held' (in stock after reservations) and 'missing' (zero left).
    Held parts on a stall are a soft hold; Phase 2's reserve() makes it final after approval.
    """
    own_session = db is None
    session = db or SessionLocal()
    try:
        held: List[str] = []
        missing: List[str] = []
        details: List[Dict[str, Any]] = []

        seen = set()
        for part_no in part_nos:
            if not part_no or part_no in seen:
                continue
            seen.add(part_no)

            part = session.query(Part).filter(Part.part_no == part_no).first()
            stock = (
                session.query(Stock)
                .filter(Stock.store_id == store_id, Stock.part_no == part_no)
                .first()
            )
            available = max(0, (stock.qty - stock.reserved)) if stock else 0

            if available > 0:
                held.append(part_no)
                status_label = "In stock · held"
            else:
                missing.append(part_no)
                status_label = "0 in stock"

            details.append(
                {
                    "part_no": part_no,
                    "category": part.category if part else "unknown",
                    "name": part.name if part else part_no,
                    "status": status_label,
                    "available_qty": available,
                }
            )

        return {"held": held, "missing": missing, "details": details}
    finally:
        if own_session:
            session.close()
