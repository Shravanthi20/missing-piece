"""
Collect every way to get a missing part and score it by the total cost of the delay.

    total = part + delivery + (hours until arrival x IDLE_BAY_COST_PER_HOUR) + wait cost
    wait cost = LOANER_CAR_COST if the part arrives after the promised pickup time, else 0

Options with a known arrival time rank first, by total. A supplier with no delivery
time is kept, flagged "call to confirm delivery time", and ranked below all of them.

That cost ranking is the first cut. The plan's final order comes from the real day: each safe
source with a known arrival is re-planned by the solver and the one whose day misses the fewest
promises wins, cost breaking ties (source/why_not.py rank_by_day, applied where the plan's options
are built in source/router.py). For one missing part that makes source + schedule a joint optimum.
"""
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from config import settings
from models import Alternative, Part, RepairOrder, Stock, Store, Supplier, Vehicle
from money import inr
from source import reliability

FLAG_NO_ETA = "call to confirm delivery time"
FLAG_ALTERNATIVE = "approved alternative part"
FLAG_RISKY_LEND = "unsafe to lend"
FLAG_OFTEN_LATE = "often late"
FLAG_PROBLEMS = "damaged or wrong before"
FLAG_RUSH = "rush delivery"


def _money(x: float) -> float:
    return round(float(x), 2)


def transfer_eta_hours(distance_km: float) -> float:
    """Courier time between stores: distance at TRANSFER_SPEED_KMH plus packing time."""
    return round(distance_km / settings.TRANSFER_SPEED_KMH + settings.TRANSFER_PACK_HOURS, 2)


def transfer_part_price(part_no: str, db: Session) -> float:
    """Internal transfer price: dealer cost (cheapest supplier price) plus a handling fee."""
    cheapest = db.query(func.min(Supplier.price)).filter(Supplier.part_no == part_no).scalar()
    base = cheapest if cheapest is not None else settings.TRANSFER_DEFAULT_PART_PRICE
    return _money(base + settings.TRANSFER_HANDLING_FEE)


def _fits(part: Part, vehicle: Optional[Vehicle]) -> bool:
    """Same make, model and model year range as the car (engine is checked when both are known)."""
    if vehicle is None:
        return False
    if part.make.lower() != vehicle.make.lower() or part.model.lower() != vehicle.model.lower():
        return False
    if not (part.year_from <= vehicle.year <= part.year_to):
        return False
    return not (part.engine and vehicle.engine) or part.engine.lower() == vehicle.engine.lower()


def _candidate_parts(part_no: str, db: Session, vehicle: Optional[Vehicle] = None) -> List[Part]:
    """The VIN-matched part itself, then any approved alternatives to it that also fit the car."""
    parts: List[Part] = []
    original = db.query(Part).filter(Part.part_no == part_no).first()
    if original:
        parts.append(original)
    alt_nos = [
        a.alt_part_no
        for a in db.query(Alternative)
        .filter(Alternative.part_no == part_no, Alternative.approved.is_(True))
        .order_by(Alternative.id)
        .all()
    ]
    for alt_no in alt_nos:
        alt = db.query(Part).filter(Part.part_no == alt_no).first()
        if alt and alt.part_no != part_no and _fits(alt, vehicle):
            parts.append(alt)
    return parts


def find_options(part_no: str, store_id: int, db: Session, vehicle: Optional[Vehicle] = None) -> List[Dict[str, Any]]:
    """
    Every way to get `part_no` to `store_id`: sister stores with at least one unreserved,
    supplier rows, and the same two for approved alternative parts. Unscored.
    """
    home = db.query(Store).filter(Store.id == store_id).first()
    home_km = home.distance_km if home else 0.0
    options: List[Dict[str, Any]] = []

    for part in _candidate_parts(part_no, db, vehicle):
        is_alt = part.part_no != part_no
        base_flags = [FLAG_ALTERNATIVE] if is_alt else []

        # 1. Sister stores where qty - reserved >= 1
        rows = (
            db.query(Stock, Store)
            .join(Store, Store.id == Stock.store_id)
            .filter(
                Stock.part_no == part.part_no,
                Stock.store_id != store_id,
                (Stock.qty - Stock.reserved) >= 1,
            )
            .order_by(Store.id)
            .all()
        )
        for stock, store in rows:
            # distance_km is measured from the home store (Store A); use the gap between the two.
            distance = abs(store.distance_km - home_km)
            risk = lend_risk(store, part.part_no, stock.qty - stock.reserved)
            flags = list(base_flags) + ([FLAG_RISKY_LEND] if risk and risk["unsafe"] else [])
            options.append(
                {
                    "source": store.name,
                    "source_type": "sister_store",
                    "source_id": store.id,
                    "part_no": part.part_no,
                    "part_name": part.name,
                    "original_part_no": part_no,
                    "is_alternative": is_alt,
                    "part_cost": transfer_part_price(part.part_no, db),
                    "delivery_cost": _money(settings.TRANSFER_COURIER_FEE),
                    "eta_hours": transfer_eta_hours(distance),
                    "distance_km": round(distance, 1),
                    "available_qty": stock.qty - stock.reserved,
                    "lend_risk": risk,
                    "flags": flags,
                }
            )

        # 2. Supplier rows for this part, each quoted time adjusted by the supplier's own record
        for sup in db.query(Supplier).filter(Supplier.part_no == part.part_no).order_by(Supplier.id).all():
            rel = reliability.stats(sup.name, db)
            buffer = (rel or {}).get("buffer_hours") or 0.0
            flags = list(base_flags)
            if sup.eta_hours is None:
                flags.append(FLAG_NO_ETA)
            if buffer and sup.eta_hours is not None:  # only a quoted time can be adjusted
                flags.append(FLAG_OFTEN_LATE)
            if (rel or {}).get("problem_rate") and sup.eta_hours is not None:
                flags.append(FLAG_PROBLEMS)
            standard = {
                "source": sup.name,
                "source_type": "supplier",
                "source_id": sup.id,
                "part_no": part.part_no,
                "part_name": part.name,
                "original_part_no": part_no,
                "is_alternative": is_alt,
                "part_cost": _money(sup.price),
                "delivery_cost": _money(sup.delivery_cost),
                "eta_hours": None if sup.eta_hours is None else round(float(sup.eta_hours) + buffer, 2),
                "quoted_eta_hours": None if sup.eta_hours is None else float(sup.eta_hours),
                "distance_km": None,
                "available_qty": None,
                "reliability": rel,
                "reliability_note": reliability.note(rel),
                "problem_rate": (rel or {}).get("problem_rate") or 0.0,
                "rush": False,
                "flags": flags,
            }
            options.append(standard)
            if sup.rush_eta_hours is not None and sup.rush_fee and sup.eta_hours is not None:
                # Express delivery for a fee: kept only if it beats the standard delivery on total (ranked_options)
                options.append({**standard, "source": f"{sup.name} (rush)", "rush": True, "rush_fee": _money(sup.rush_fee),
                                "delivery_cost": _money(sup.delivery_cost + sup.rush_fee),
                                "eta_hours": round(float(sup.rush_eta_hours) + buffer, 2),
                                "quoted_eta_hours": float(sup.rush_eta_hours), "flags": flags + [FLAG_RUSH]})
    return options


def lend_risk(store: Store, part_no: str, free: int) -> Optional[Dict[str, Any]]:
    """How likely `store` is to run short itself if it lends one of its `free` units (lend_risk/model.py)."""
    import clock
    from lend_risk.model import assess

    return assess(store.id, store.name, part_no, free, clock.now(), settings.LEND_RESTOCK_DAYS, settings.LEND_RISK_UNSAFE)


def score(option: Dict[str, Any], ro: RepairOrder, reference_time: datetime) -> Dict[str, Any]:
    """Add part_and_delivery, idle_bay_cost, wait_cost, total and arrives_at to an option."""
    scored = dict(option)
    part_and_delivery = _money(option["part_cost"] + option["delivery_cost"])
    eta = option.get("eta_hours")
    scored["part_and_delivery"] = part_and_delivery

    if eta is None:
        # Never guess a delivery time: idle and wait costs are unknown until someone calls.
        scored.update(idle_bay_cost=0.0, wait_cost=0.0, risk_cost=0.0, total=part_and_delivery, arrives_at=None,
                      total_known=False)
        return scored

    arrives_at = reference_time + timedelta(hours=eta)
    idle = _money(eta * settings.IDLE_BAY_COST_PER_HOUR)
    late = ro.promised_at is not None and arrives_at > ro.promised_at
    wait = _money(settings.LOANER_CAR_COST if late else 0.0)
    # A supplier that sends damaged or wrong parts: the expected cost of waiting all over again for another
    risk = _money((option.get("problem_rate") or 0.0) * eta * settings.IDLE_BAY_COST_PER_HOUR)
    scored.update(
        idle_bay_cost=idle,
        wait_cost=wait,
        risk_cost=risk,
        total=_money(part_and_delivery + idle + wait + risk),
        arrives_at=arrives_at,
        total_known=True,
    )
    return scored


def rank(options: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    The cost ranking. Known arrival time first (by total, then sooner), unknown arrival last (by
    total). A sister store that would likely run short itself by lending goes below every safe
    source with a known arrival time.

    This is not the final order: why_not.rank_by_day re-orders the safe sources with a known
    arrival by the day each one gives (fewest missed promises, then fewest minutes late, then this
    total), so a cheaper source that would make customers miss their promised time loses.
    """
    ordered = sorted(
        options,
        key=lambda o: (
            o.get("eta_hours") is None,
            bool((o.get("lend_risk") or {}).get("unsafe")),
            o["total"],
            o.get("eta_hours") or 0.0,
            o["is_alternative"],
            o["source"],
        ),
    )
    for i, o in enumerate(ordered, start=1):
        o["rank"] = i
    return ordered


def order_key(ro_id: int, option: Dict[str, Any]) -> str:
    """Unique per RO, part and source (and delivery speed), so a retry or double tap can never order twice."""
    return f"{ro_id}:{option['part_no']}:{option['source_type']}-{option['source_id']}" + ("-rush" if option.get("rush") else "")


def ranked_options(
    part_no: str, ro: RepairOrder, reference_time: datetime, db: Session
) -> List[Dict[str, Any]]:
    """find_options -> score -> rank, with an order key on each option."""
    vehicle = db.query(Vehicle).filter(Vehicle.vin == ro.vin).first()
    scored = [score(o, ro, reference_time) for o in find_options(part_no, ro.store_id, db, vehicle)]
    scored = _worth_rushing(scored)
    ranked = rank(scored)
    for o in ranked:
        o["order_key"] = order_key(ro.id, o)
    return ranked


def _worth_rushing(scored: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    A rush delivery is offered only when the bay time it saves is worth more than its fee: its total
    (fee included) must be below the same supplier's standard delivery. Each kept one says why.
    """
    out = []
    for o in scored:
        if not o.get("rush"):
            out.append(o)
            continue
        std = next((s for s in scored if not s.get("rush") and s["source_type"] == "supplier"
                    and s["source_id"] == o["source_id"] and s["part_no"] == o["part_no"]), None)
        if std is None or not std.get("total_known") or o["total"] >= std["total"]:
            continue
        saved_h = round(std["eta_hours"] - o["eta_hours"], 2)
        saved = _money(std["idle_bay_cost"] + std["wait_cost"] + std.get("risk_cost", 0)
                       - o["idle_bay_cost"] - o["wait_cost"] - o.get("risk_cost", 0))
        out.append({**o, "rush_saves_hours": saved_h, "rush_saves": saved,
                    "rush_note": f"Rush costs {inr(o['rush_fee'])} more and arrives {_hours(saved_h)} sooner: "
                                 f"{inr(saved)} less idle bay and waiting, so it pays for itself."})
    return out


def option_reason(option: Dict[str, Any], top: Dict[str, Any]) -> str:
    """Short deterministic line for options other than #1."""
    if option.get("eta_hours") is None:
        return "No delivery time from the supplier: call to confirm before choosing it."
    if top.get("eta_hours") is None:
        return "Known delivery time."
    parts: List[str] = []
    extra = _money(option["total"] - top["total"])
    day, best = option.get("day"), top.get("day")
    if day and best:  # #1 was chosen by the day it gives: say what this one's day loses first
        missed = len(day["missed"]) - len(best["missed"])
        not_ready = len(day.get("not_ready", [])) - len(best.get("not_ready", []))
        late = _late_minutes(day) - _late_minutes(best)
        if missed > 0:
            parts.append(f"misses {missed} more promised pickup{'s' if missed > 1 else ''}")
        elif not_ready > 0:
            parts.append(f"{not_ready} more car{'s' if not_ready > 1 else ''} not ready today")
        elif late > 0:
            h, m = divmod(late, 60)
            longer = (f"{h} h {m:02d} min" if m else f"{h} hour{'s' if h > 1 else ''}") if h else f"{m} minute{'s' if m > 1 else ''}"
            parts.append(f"customers wait {longer} longer past their promised times")
    if extra > 0:
        parts.append(f"{inr(extra)} more than #1")
    elif extra < 0:
        parts.append(f"{inr(-extra)} less than #1")
    later = round(option["eta_hours"] - top["eta_hours"], 2)
    if later > 0:
        parts.append(f"arrives {_hours(later)} later")
    elif later < 0:
        parts.append(f"arrives {_hours(-later)} sooner")
    if option["wait_cost"] > 0:
        parts.append("misses the promised time (loaner car)")
    risk = option.get("lend_risk") or {}
    if risk.get("unsafe"):
        parts.insert(0, f"unsafe to lend: {round(risk['p'] * 100)}% chance {option['source'].split(' - ')[0]} runs short")
    text = ", ".join(parts) or "Same total as #1"
    return text[0].upper() + text[1:] + "."


def _late_minutes(day: Dict[str, Any]) -> int:
    return int(day.get("late_minutes", round(day.get("late_hours", 0.0) * 60)))


def _hours(h: float) -> str:
    """'under a minute', '45 minutes', '2 hours', 'about 4 hours' (never '3.99 hours' or '1 minutes')."""
    m = h * 60
    if m < 1.5:
        return "under a minute"
    if m < 59.5:
        m = round(m)
        return "1 minute" if m == 1 else f"{m} minutes"
    half = round(h * 2) / 2
    words = f"{half:g} hour" + ("" if half == 1 else "s")
    return words if abs(half - h) < 0.01 else f"about {words}"


def hours_text(h: Optional[float]) -> str:
    return "unknown" if h is None else _hours(h)
