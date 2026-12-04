"""
Stocking tips: which parts caused the most stalls in the last 30 days, and how many more to keep.

Rule: group the stalls of the last 30 days (shop clock) by missing part and store, take the
top 5, and suggest keeping enough extra to cover half of those stalls (rounded up), e.g.
4 water-pump stalls -> "Keep 2 more water pumps at Store A".
"""
import math
from collections import Counter
from datetime import timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

import clock
from models import Part, RepairOrder, Stall, Store

COUNTED = ("open", "sourced", "resolved")  # dismissed and "clear" notes were never real stalls


def _count_noun(category: str, n: int) -> str:
    """'1 water pump', '2 water pumps', '1 brake rotor', '2 brake rotors'."""
    singular = category[:-1] if category.endswith("s") and not category.endswith("ss") else category
    if n == 1:
        return singular
    return singular[:-1] + "ies" if singular.endswith("y") else singular + "s"


def stocking_tips(db: Session, store_id: Optional[int] = None, days: int = 30, top: int = 5) -> List[Dict[str, Any]]:
    since = clock.now() - timedelta(days=days)
    counts: Counter = Counter()
    for stall, ro in (
        db.query(Stall, RepairOrder)
        .join(RepairOrder, RepairOrder.id == Stall.ro_id)
        .filter(Stall.status.in_(COUNTED), Stall.created_at >= since)
        .all()
    ):
        if store_id is not None and ro.store_id != store_id:
            continue
        for pno in stall.missing or []:
            counts[(ro.store_id, pno)] += 1
    tips = []
    for (sid, pno), n in counts.most_common(top):
        part = db.query(Part).filter(Part.part_no == pno).first()
        store = db.query(Store).filter(Store.id == sid).first()
        more = math.ceil(n / 2)
        category = part.category if part else pno
        store_name = (store.name if store else f"Store {sid}").split(" - ")[0]
        car = f"{part.make} {part.model}" if part else ""
        tips.append(
            {
                "store_id": sid,
                "store": store_name,
                "part_no": pno,
                "part_name": part.name if part else pno,
                "category": category,
                "stalls": n,
                "keep_more": more,
                "tip": f"Keep {more} more {_count_noun(category, more)}" + (f" for the {car}" if car else "") + f" at {store_name}",
                "why": f"{n} {'stall' if n == 1 else 'stalls'} in the last {days} days {'was' if n == 1 else 'were'} waiting on {pno}",
            }
        )
    return tips
