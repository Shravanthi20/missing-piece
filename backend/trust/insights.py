"""
Stocking tips: which parts caused the most stalls in the last 30 days, and how many more to keep.

Rule: group the stalls of the last 30 days (shop clock) by missing part and store, take the
top 5, and suggest keeping enough extra to cover half of those stalls (rounded up), e.g.
4 water-pump stalls -> "Keep 2 more water pumps at Store A".

Every stall before today was seeded as demo history; today's stalls are real ones from the demo,
so reporting a part today adds one to its count. Each tip says what it is based on, and the
manager can order the extra units (restock): a transfer from a sister store that has spare ones
(never its last unit), otherwise the cheapest supplier.

Money on each tip: stocking the extra units costs units x the cheapest supplier price; the stalls
cost idle bay hours x the idle-hour rate, where a stall's idle hours are how long its part took to
come (the approved plan's delivery time, or else the quickest supplier's).
"""
import json
import math
from collections import Counter
from datetime import timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

import clock
from config import settings
from models import AppState, Part, Plan, RepairOrder, Stall, Stock, Store, Supplier
from money import inr

DEFAULT_WAIT_HOURS = 4.0  # a part with no known delivery time

COUNTED = ("open", "sourced", "resolved")  # dismissed and "clear" notes were never real stalls


def _count_noun(category: str, n: int) -> str:
    """'1 water pump', '2 water pumps', '1 brake rotor', '2 brake rotors'."""
    singular = category[:-1] if category.endswith("s") and not category.endswith("ss") else category
    if n == 1:
        return singular
    return singular[:-1] + "ies" if singular.endswith("y") else singular + "s"


def _quickest_supplier(part_no: str, db: Session) -> Optional[Supplier]:
    sups = db.query(Supplier).filter(Supplier.part_no == part_no).all()
    timed = [x for x in sups if x.eta_hours is not None]
    return min(timed, key=lambda x: x.eta_hours) if timed else None


def _unit_price(part_no: str, db: Session) -> float:
    sups = db.query(Supplier).filter(Supplier.part_no == part_no).all()
    return min((x.price for x in sups), default=settings.TRANSFER_DEFAULT_PART_PRICE)


def _waited_hours(stall: Stall, part_no: str, db: Session) -> float:
    """How long the bay waited for this part: the approved plan's delivery time, else the quickest supplier's."""
    plan = (db.query(Plan).filter(Plan.ro_id == stall.ro_id, Plan.status == "approved", Plan.created_at >= stall.created_at)
            .order_by(Plan.id).first())
    for o in ((plan.chosen_option or {}).get("options", []) if plan else []):
        if o.get("part_no") == part_no and o.get("eta_hours") is not None:
            return float(o["eta_hours"])
    sup = _quickest_supplier(part_no, db)
    return float(sup.eta_hours) if sup else DEFAULT_WAIT_HOURS


def stocking_tips(db: Session, store_id: Optional[int] = None, days: int = 30, top: Optional[int] = 5) -> List[Dict[str, Any]]:
    now = clock.now()
    since = now - timedelta(days=days)
    counts: Counter = Counter()
    first: Dict[tuple, Any] = {}
    today: Counter = Counter()
    per_day: Dict[tuple, List[int]] = {}
    waited: Counter = Counter()
    for stall, ro in (
        db.query(Stall, RepairOrder)
        .join(RepairOrder, RepairOrder.id == Stall.ro_id)
        .filter(Stall.status.in_(COUNTED), Stall.created_at >= clock.to_utc(since))
        .all()
    ):
        if store_id is not None and ro.store_id != store_id:
            continue
        for pno in stall.missing or []:
            k = (ro.store_id, pno)
            counts[k] += 1
            day = clock.from_utc(stall.created_at).date()  # created_at is UTC; the day is the store's
            first[k] = min(first.get(k, day), day)
            ago = (now.date() - day).days
            strip = per_day.setdefault(k, [0] * days)
            if 0 <= ago < days:
                strip[days - 1 - ago] += 1
            waited[k] += _waited_hours(stall, pno, db)
            if day >= now.date():
                today[k] += 1
    tips = []
    for (sid, pno), n in counts.most_common(top):
        part = db.query(Part).filter(Part.part_no == pno).first()
        store = db.query(Store).filter(Store.id == sid).first()
        more = math.ceil(n / 2)
        shelf = db.query(Stock).filter(Stock.store_id == sid, Stock.part_no == pno).first()
        free = max(0, shelf.qty - shelf.reserved) if shelf else 0
        price = _unit_price(pno, db)
        hours = round(waited[(sid, pno)], 1)
        lost = hours * settings.IDLE_BAY_COST_PER_HOUR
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
                "since": first[(sid, pno)].isoformat(),
                "today": today[(sid, pno)],
                "history": n - today[(sid, pno)],
                "formula": f"{n} {'stall' if n == 1 else 'stalls'} in {days} days, halved and rounded up = keep {more} more",
                "ordered": restocks(sid, db).get(pno),
                "make": part.make if part else "",
                "fits": (f"{part.make} {part.model} {part.engine}, {part.year_from}-{part.year_to}" if part else ""),
                "on_shelf": free,
                "suggested": free + more,
                "days": per_day.get((sid, pno), [0] * days),
                "unit_price": price,
                "stock_cost": round(more * price, 2),
                "idle_hours": hours,
                "idle_cost": round(lost, 2),
                "cost_formula": (f"{more} x {inr(price)} (cheapest supplier price) = {inr(more * price)}; "
                                 f"{n} {'stall' if n == 1 else 'stalls'} waited about {hours:g} h for the part "
                                 f"x {inr(settings.IDLE_BAY_COST_PER_HOUR)} an idle bay hour = {inr(lost)}"),
                "covers_days": round(days * more / n),
            }
        )
    return sorted(tips, key=lambda x: -x["idle_cost"])


def _key(store_id: int) -> str:
    return f"restock:{store_id}"


def restocks(store_id: int, db: Session) -> Dict[str, Dict[str, Any]]:
    """Restock requests already made for this store, by part number."""
    row = db.query(AppState).filter(AppState.key == _key(store_id)).first()
    return json.loads(row.value) if row else {}


def restock(store_id: int, part_no: str, qty: int, by: str, db: Session) -> Dict[str, Any]:
    """
    Order `qty` more of a part for this store's shelf: a transfer from the sister store with the most
    spare units, if one can send them and still keep at least one, else the cheapest supplier.
    """
    from trust.audit import audit

    part = db.query(Part).filter(Part.part_no == part_no).first()
    if part is None:
        raise ValueError("Unknown part")
    here = db.query(Store).filter(Store.id == store_id).first()
    spare = []
    for st, store in db.query(Stock, Store).join(Store, Store.id == Stock.store_id).filter(
            Stock.part_no == part_no, Stock.store_id != store_id).all():
        free = st.qty - st.reserved
        if free - qty >= 1:
            spare.append((free, store))
    now = clock.now()
    if spare:
        from source.options import transfer_eta_hours

        free, store = max(spare, key=lambda x: x[0])
        source, how = store.name.split(" - ")[0], "transfer"
        arrives = now + timedelta(hours=transfer_eta_hours(abs(store.distance_km - (here.distance_km if here else 0))))
        detail = f"a transfer of {qty} from {source}, which has {free} free and keeps {free - qty}"
    else:
        sup = (db.query(Supplier).filter(Supplier.part_no == part_no)
               .order_by(Supplier.price + Supplier.delivery_cost).first())
        if sup is None:
            raise ValueError("No store or supplier can send this part")
        source, how = sup.name, "order"
        arrives = now + timedelta(hours=sup.eta_hours) if sup.eta_hours is not None else None
        detail = f"an order of {qty} from {sup.name} at {inr(sup.price)} each"
    entry = {"qty": qty, "source": source, "how": how, "at": now.isoformat(), "by": by,
             "arrives_at": arrives.replace(second=0, microsecond=0).isoformat() if arrives else None}
    saved = restocks(store_id, db)
    saved[part_no] = entry
    row = db.query(AppState).filter(AppState.key == _key(store_id)).first()
    if row:
        row.value = json.dumps(saved)
    else:
        db.add(AppState(key=_key(store_id), value=json.dumps(saved)))
    where = (here.name if here else f"Store {store_id}").split(" - ")[0]
    audit(db, by, "restock_requested", {"store_id": store_id, "part_no": part_no, "qty": qty, "source": source, "how": how},
          f"Asked for {qty} more {_count_noun(part.category, qty)} ({part_no}) for {where}'s shelf: {detail}.")
    db.commit()
    return entry
